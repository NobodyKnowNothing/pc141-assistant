"""Test helpers: fake models, an in-memory store, and a small fixture corpus.

Nothing here reads files/ or calls a model, so changing the course documents never breaks tests.
"""
import asyncio
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from models import OutOfQuota  # noqa: E402


def run(coro):
    return asyncio.run(coro)


class FakeModels:
    """Embeds by hashed word counts (similar wording -> similar vectors), reranks by shared words,
    and labels sections with a canned reply. Counts every call."""

    name = {"embed": "fake-embed", "rerank": "fake-rerank", "generate": "fake-generate"}
    dim = 32

    def __init__(self, reply=None, quota_after=None):
        self.reply = reply
        self.quota_after = quota_after  # raise OutOfQuota after this many generate calls
        self.calls = {"embed": 0, "rerank": 0, "generate": 0}

    async def embed(self, texts):
        self.calls["embed"] += len(texts)
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for w in re.findall(r"\w+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
            n = math.sqrt(sum(x * x for x in v)) or 1
            out.append([x / n for x in v])
        return out

    async def rerank(self, query, texts):
        self.calls["rerank"] += 1
        words = set(re.findall(r"\w+", query.lower()))
        return [len(words & set(re.findall(r"\w+", t.lower()))) / max(len(words), 1) for t in texts]

    async def generate(self, system, user, schema, temperature=0.1, max_tokens=1200):
        self.calls["generate"] += 1
        if self.quota_after is not None and self.calls["generate"] > self.quota_after:
            raise OutOfQuota("4006: you have used up your daily free allocation")
        if "Section text:" in user:  # a label request
            section = re.search(r"Section: (.*)", user).group(1)
            return {"about": f"About {section}.", "questions": [f"what about {section.lower()}?"], "terms": ["term"]}
        return self.reply


class MemoryStore:
    def __init__(self):
        self.data = {}
        self.puts = 0

    async def get(self, key):
        return self.data.get(key)

    async def put(self, key, value):
        self.puts += 1
        self.data[key] = value


# Course "PDFs": file name -> sections, returned by a fake pdf_sections.
COURSE = {
    "PC141 Lab Syllabus.pdf": [
        {"section": "Attendance", "pages": [1], "text": "Attendance at all labs is mandatory. If you miss a lab, email the instructor."},
        {"section": "Plagiarism Policy", "pages": [2], "text": "Plagiarism will result in a grade of zero on the affected lab."},
        {"section": "Announcements", "pages": [3], "text": "Labs are held on alternate weeks in Room N2089."},
        {"section": "Announcements > Schedule", "pages": [3], "text": "PC141-L04 September 16 Wednesday 8:30 am"},
    ],
    "PC141 Lab Manual.pdf": [
        {"section": "4 Summary", "pages": [9], "text": "Item Weight (%) In-lab Tasks 40 Post-lab 60"},
    ],
}

CAL = "https://academic-calendar.wlu.ca/"
REGS = "University Undergraduate Regulations"


def edition_html(y, s, exams, fall, winter, start):
    """An edition's front page, its Regulations and its dates list. Every id differs by edition."""
    return {
        f"{CAL}index_old.php?cal=1&y={y}": f'<a href="section.php?cal=1&s={s}&y={y}">{REGS}</a> <a href="section.php?cal=3&s=1188&y=94">{REGS}</a> <a href="dates.php?cal=1&y={y}">All Dates</a>',
        f"{CAL}section.php?cal=1&s={s}&y={y}": f'<ul><li><a href="section.php?cal=1&s={s}&y={y}">{REGS}</a><ul><li><a href="section.php?cal=1&s={s}&sp={exams}&ss=1&y={y}">Examinations</a></li></ul></li></ul>',
        f"{CAL}dates.php?cal=1&y={y}": f'<a href="dates.php?cal=1&t={fall}&y={y}">Fall Term {start} - 12-week courses</a> <a href="dates.php?cal=1&t={winter}&y={y}">Winter Term {start + 1} - 12-week courses</a> <a href="dates.php?cal=1&t=1&y={y}">Fall Term {start} - 6-week courses</a>',
    }


# The Calendar's home page, with next year's edition already published (in the spring).
CALENDAR_HTML = {
    CAL: "<h2>2027/2028 Calendars</h2><a href='/index_old.php?cal=1&y=95'>2027/2028 Undergraduate Calendar</a>"
    "<h2>2026/2027 Calendars</h2><a href='/index_old.php?cal=1&y=93'>2026/2027 Undergraduate Calendar</a> <a href='/index_old.php?cal=3&y=94'>2026/2027 Graduate Calendar</a>"
    "<h2>2025/2026 Calendars</h2><a href='/index_old.php?cal=1&y=92'>2025/2026 Undergraduate Calendar</a>",
    **edition_html(92, 1156, 3827, 455, 456, 2025),
    **edition_html(93, 1174, 3905, 462, 463, 2026),
    **edition_html(95, 1190, 3990, 470, 471, 2027),
}
EXAMS_URL = f"{CAL}section.php?cal=1&s=1174&sp=3905&ss=1&y=93"  # in 2026/2027
LOOKUP = [CAL, f"{CAL}index_old.php?cal=1&y=93", f"{CAL}section.php?cal=1&s=1174&y=93"]  # what a lookup fetches

PAGES = [
    {"id": "exams", "title": "Examinations", "calendar": [REGS, "Examinations"]},
    {"id": "policy-1", "title": "Policy 1", "publisher": "Policies", "url": "https://www.wlu.ca/about/governance/assets/resources/1.html"},
]

PAGE_HTML = {
    **CALENDAR_HTML,
    EXAMS_URL: "<html><body><main><h2>Deferred exams</h2><p>A student who misses a final exam for illness may apply for a deferred exam within five days.</p></main></body></html>",
    "https://www.wlu.ca/about/governance/assets/resources/1.html": "<html><body><main><h2>Penalties</h2><p>A first offence of academic misconduct normally results in a grade of zero on the work.</p></main></body></html>",
}


class Fetcher:
    def __init__(self, html=PAGE_HTML):
        self.html = dict(html)
        self.fetched = []

    def __call__(self, url):
        self.fetched.append(url)
        if url not in self.html:
            raise RuntimeError("HTTP Error 503")
        return self.html[url]


@pytest.fixture
def course_files(tmp_path, monkeypatch):
    """A files/ folder of fake PDFs; pdf_sections reads their sections from COURSE (editable)."""
    import indexer.build

    files = tmp_path / "files"
    files.mkdir()
    sections = json.loads(json.dumps(COURSE))
    for name in sections:
        (files / name).write_bytes(b"%PDF-1.4 " + name.encode())

    def fake_pdf_sections(path):
        if path.name not in sections:
            return []
        return [dict(s) for s in sections[path.name]]

    monkeypatch.setattr(indexer.build, "pdf_sections", fake_pdf_sections)
    return files, sections


@pytest.fixture
def built(tmp_path, course_files):
    """A built fixture index: (index folder, models, store)."""
    from datetime import date

    from indexer.build import build

    files, _ = course_files
    models, store = FakeModels(), MemoryStore()
    out = tmp_path / "index"
    run(build(models, store, out_dir=out, files_dir=files, today=date(2026, 11, 20), fetch=Fetcher(), pages=PAGES))
    return out, models, store
