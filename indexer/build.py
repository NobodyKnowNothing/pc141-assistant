"""Building the index from files/ and the Laurier pages, reusing everything that hasn't changed.

The build starts from the previous index (index/ if it exists, else the one saved in the state
store), so a section whose text hasn't changed keeps its vector, and a Laurier page fetched this
term isn't fetched again. Labels come from the store too (indexer/labels.py). So a typical build,
after a PDF upload, labels and embeds only that PDF's new sections.

Nothing is used until the new index passes its checks (indexer/output.py); any error stops the
build and the previous index stays live.
"""
import hashlib
import json
import re
import subprocess
import time
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

import config

from .calendar import calendar_pages
from .labels import add_labels, search_text
from .output import FORMAT, from_bundle, read_index, write_index
from .pdf_sections import pdf_sections
from .web_sections import page_sections, page_title, revised_date

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "files"
INDEX = ROOT / "index"
USER_AGENT = "PC141-Course-Assistant/2.0 (+https://pc141-assistant.vercel.app)"
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]|[ .]$')  # names Windows (and so some Git clones) can't use
SHRINK = 0.5  # a re-fetched page with less than half its previous text is suspect


def sha(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def commit():
    """The commit being built: Workers Builds says it; elsewhere ask git."""
    import os

    if c := os.environ.get("WORKERS_CI_COMMIT_SHA"):
        return c
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except OSError:
        return None


# --- Course PDFs ----------------------------------------------------------------------------


def course_chunks(files_dir, warnings):
    """(documents, chunks) for every readable PDF in files_dir. The file name is the citation name."""
    documents, chunks, seen = [], [], {}
    for path in sorted(Path(files_dir).iterdir(), key=lambda p: p.name.lower()):
        if path.name.startswith(".") or path.is_dir():
            continue
        if path.suffix.lower() != ".pdf":
            warnings.append(f"files/{path.name} was ignored: only PDFs are used.")
            continue
        if path.name.lower() in seen:
            warnings.append(f"files/{path.name} was ignored: it has the same name as files/{seen[path.name.lower()]} apart from capital letters.")
            continue
        seen[path.name.lower()] = path.name
        if BAD_NAME.search(path.stem):
            warnings.append(f'files/{path.name}: rename it without any of < > : " / \\ | ? * (or a trailing space or dot), which Windows can\'t use in file names.')
        try:
            sections = pdf_sections(path)
        except Exception as e:
            warnings.append(f"files/{path.name} was skipped: it couldn't be read as a PDF ({type(e).__name__}: {e}).")
            continue
        if not sections:
            warnings.append(f"files/{path.name} was skipped: it has no readable text. Is it a scan? Export it from Word, Google Docs or MyLS instead.")
            continue
        title = " ".join(path.stem.split())
        for i, sec in enumerate(sections, start=1):
            chunks.append({"id": f"{path.stem}#{i}", "kind": "pc141", "title": title, "file": path.name, **sec})
        documents.append({"file": path.name, "title": title, "sha256": sha(path.read_bytes()), "sections": len(sections)})
        print(f"  {path.name}: {len(sections)} sections", flush=True)
    return documents, chunks


# --- Laurier pages --------------------------------------------------------------------------


def fetch_page(url):
    """The page's HTML, fetched politely (one request a second)."""
    time.sleep(1)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as res:
        if "/404" in res.url:
            raise RuntimeError(f"the page has moved ({res.url})")
        return res.read().decode("utf-8", errors="replace")


def parse_page(page, html):
    title = page.get("title") or page_title(html)
    meta = {"title": title, "publisher": page["publisher"], "authority": config.authority(page["url"])}
    if meta["authority"] == "policy" and (revised := revised_date(html)):
        meta["revised"] = revised
    sections = page_sections(html, {"url": page["url"], "title": title})
    chunks = [{"id": f"{page['id']}#{i}", "kind": "laurier", **meta, **sec, "search_text": f"{title} | {sec['section']}\n{sec['text']}"} for i, sec in enumerate(sections, start=1)]
    return title, chunks


def laurier_chunks(pages, previous, today, refresh, fetch, warnings):
    """(page records, chunks). A page is fetched when asked to, when it's new or its URL changed,
    or when its saved copy predates the current term; otherwise its previous sections are kept.
    A failed or much shorter fetch, or a Calendar page that couldn't be looked up ("error"),
    keeps the previous copy, with a warning."""
    prev_pages = {p["id"]: p for p in previous["pages"]}
    prev_chunks = {}
    for c in previous["chunks"]:
        prev_chunks.setdefault(c["id"].split("#")[0], []).append(c)
    term = config.term_start(today)
    records, chunks = [], []
    for page in pages:
        old = prev_pages.get(page["id"])
        kept = prev_chunks.get(page["id"], [])

        def keep_previous(reason):
            if kept:
                warnings.append(f"Laurier page {page['id']} couldn't be refreshed ({reason}); the copy from {old['fetched']} is still used.")
                records.append(old)
                chunks.extend(kept)
            else:
                where = f": {page['url']}" if page.get("url") else ""
                warnings.append(f"Laurier page {page['id']} couldn't be fetched ({reason}), so it isn't in the index{where}")

        if "error" in page:
            keep_previous(page["error"])
            continue
        due = refresh or not old or not kept or old["url"] != page["url"] or date.fromisoformat(old["fetched"]) < term
        if not due:
            records.append(old)
            chunks += kept
            continue
        try:
            title, new = parse_page(page, fetch(page["url"]))
            if not new:
                raise RuntimeError("no readable content")
            if kept and old["url"] == page["url"] and sum(len(c["text"]) for c in new) < SHRINK * sum(len(c["text"]) for c in kept):
                raise RuntimeError("the page came back with less than half its previous text")
        except Exception as e:
            keep_previous(e)
            continue
        records.append({"id": page["id"], "url": page["url"], "title": title, "fetched": today.isoformat(), "sections": len(new)})
        chunks += new
        print(f"  {page['id']}: {len(new)} sections", flush=True)
    return records, chunks


# --- The build ------------------------------------------------------------------------------


async def previous_index(out_dir, store):
    """The index to start from: out_dir's, else the store's backup. None if there's neither."""
    found = read_index(out_dir)
    if found is None:
        found = from_bundle(await store.get("index"))
        print("Starting from the index saved in the state store" if found else "No previous index: building from scratch", flush=True)
    else:
        print(f"Starting from {out_dir}", flush=True)
    return found


async def build(models, store, out_dir=INDEX, files_dir=FILES, refresh_laurier=False, from_scratch=False, today=None, fetch=fetch_page, pages=None):
    """Builds and checks the index in out_dir. Returns its manifest; raises if it can't be built."""
    today = today or datetime.now(timezone.utc).date()
    pages = config.LAURIER_PAGES if pages is None else pages
    warnings = []

    previous = None if from_scratch else await previous_index(out_dir, store)
    vectors_by_text = {}
    prev = {"pages": [], "chunks": [], "calendar": None}
    if previous:
        manifest, sections, phrases, vectors = previous
        prev = {"pages": manifest.get("laurier", []), "chunks": [s for s in sections if s["kind"] == "laurier"], "calendar": manifest.get("calendar")}
        if manifest["models"]["embed"] == models.name["embed"]:
            texts = [s["search_text"] for s in sections] + [p for _, p in phrases]
            vectors_by_text = {sha(t): v for t, v in zip(texts, vectors)}
        else:
            print(f"The embedding model changed ({manifest['models']['embed']} -> {models.name['embed']}): embedding everything again", flush=True)

    print("Course documents", flush=True)
    documents, course = course_chunks(files_dir, warnings)
    if not course:
        raise RuntimeError("No course sections: files/ has no readable PDF.")
    warnings += await add_labels(course, models, store, config.MAX_LABELS_PER_BUILD)
    for c in course:
        c["search_text"] = search_text(c)
    for d in documents:
        d["unlabelled"] = sum(1 for c in course if c["file"] == d["file"] and not c.get("label"))

    print("Laurier pages", flush=True)
    calendar, pages = calendar_pages(pages, prev["calendar"], today, refresh_laurier, fetch, warnings)
    if calendar:
        print(f"  Academic Calendar {calendar['year']}: {calendar['url']}", flush=True)
    laurier_pages, laurier = laurier_chunks(pages, prev, today, refresh_laurier, fetch, warnings)

    sections = course + laurier
    phrases = [[i, p] for i, c in enumerate(sections) if c.get("label") for p in [c["label"]["about"], *c["label"]["questions"]]]
    texts = [s["search_text"] for s in sections] + [p for _, p in phrases]
    missing = list(dict.fromkeys(t for t in texts if sha(t) not in vectors_by_text))
    print(f"Embedding {len(missing)} new texts ({len(texts) - len(missing)} reused)", flush=True)
    for t, v in zip(missing, await models.embed(missing)):
        vectors_by_text[sha(t)] = v
    vectors = [vectors_by_text[sha(t)] for t in texts]

    manifest = {
        "format": FORMAT,
        "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": commit(),
        "models": dict(models.name),
        "dim": len(vectors[0]),
        "documents": documents,
        "laurier": laurier_pages,
        "calendar": calendar,
        "sections": {"pc141": len(course), "laurier": len(laurier), "unlabelled": sum(d["unlabelled"] for d in documents)},
        "warnings": warnings,
    }
    write_index(out_dir, manifest, sections, phrases, vectors)
    print(f"Built {out_dir}: {len(course)} course and {len(laurier)} Laurier sections, {len(warnings)} warnings", flush=True)
    for w in warnings:
        print(f"  warning: {w}", flush=True)
    return manifest


async def record(store, ok, **fields):
    """Saves the result of this build attempt for /status."""
    entry = {"ok": ok, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit(), **fields}
    await store.put("build", json.dumps(entry, ensure_ascii=False))
