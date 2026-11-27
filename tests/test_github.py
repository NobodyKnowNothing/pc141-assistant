"""Reported answers as GitHub issues (api/github.py), against a fake GitHub."""
import json
import re
from datetime import timedelta

import api
import config
import pytest
from api.github import GitHub
from storage.local import SQLiteDatabase

from .conftest import PAGES, run
from .test_api import NOW, REPLY, call, ctx


@pytest.fixture(autouse=True)
def fixture_pages(monkeypatch):
    monkeypatch.setattr(config, "LAURIER_PAGES", PAGES)


# What the site sends: the checked answer, its claims marked verified or not.
ANSWER = {**REPLY, "pc141": [{**REPLY["pc141"][0], "verified": True}], "sources": [{"n": 1, "title": "PC141 Lab Syllabus", "section": "Attendance"}]}


class FakeGitHub:
    """GitHub's REST API for one repository: records every request."""

    def __init__(self, private=True, fail=None):
        self.private = private
        self.fail = fail  # an HTTP status, or an exception, for every request
        self.calls = []
        self.issues = []

    async def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url, headers, body))
        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            return self.fail, '{"message": "Server Error"}'
        if method == "GET" and url == f"https://api.github.com/repos/{config.GITHUB_REPO}":
            return 200, json.dumps({"full_name": config.GITHUB_REPO, "private": self.private})
        if method == "POST" and url == f"https://api.github.com/repos/{config.GITHUB_REPO}/issues":
            self.issues.append(json.loads(body))
            return 201, json.dumps({"number": len(self.issues)})
        return 404, '{"message": "Not Found"}'


def report(built, fake, body=None, db=None, ip="1.2.3.4"):
    c = ctx(built, db=db, ip=ip)
    c.github = GitHub("secret-token", fake, config.GITHUB_REPO)
    body = body or {"question": "Do I have to attend labs?", "answer": ANSWER, "comment": "The syllabus says it's optional now"}
    return c, call(c, "POST", "/api/report", body)


def fenced(markdown):
    """For each line of `markdown`: is it inside a fenced code block (by CommonMark's rules)?"""
    inside, fence, out = False, "", []
    for line in markdown.split("\n"):
        if not inside and (m := re.match(r" {0,3}(`{3,})[^`]*$", line)):
            inside, fence = True, m.group(1)
            out.append((line, False))
        elif inside and re.fullmatch(r" {0,3}`{%d,}\s*" % len(fence), line):
            inside = False
            out.append((line, False))
        else:
            out.append((line, inside))
    return out


def test_a_report_opens_an_issue_with_the_question_note_and_answer(built):
    fake = FakeGitHub()
    c, result = report(built, fake)
    assert result == (200, {"ok": True})
    [issue] = fake.issues
    assert issue["title"] == "Report #1: Do I have to attend labs?" and issue["labels"] == ["report"]
    for text in ["Do I have to attend labs?", "The syllabus says it's optional now", "Status: answered", "1. Attendance is mandatory. [1] (verified)", 'Quote: "Attendance at all labs is mandatory."', "[1] PC141 Lab Syllabus > Attendance"]:
        assert text in issue["body"]
    assert f"from the index built {c.corpus.manifest['built']}" in issue["body"]
    # The token goes only to GitHub, in the Authorization header.
    method, url, headers, _ = fake.calls[-1]
    assert headers["Authorization"] == "Bearer secret-token" and headers["User-Agent"] and url.startswith("https://api.github.com/")
    # The report is in the database too.
    assert [r["question"] for r in run(c.db.execute("SELECT question FROM reports"))] == ["Do I have to attend labs?"]


def test_nothing_is_posted_while_the_repository_is_public(built):
    fake = FakeGitHub(private=False)
    c, result = report(built, fake)
    assert result == (200, {"ok": True}) and fake.issues == [] and [m for m, *_ in fake.calls] == ["GET"]
    assert len(run(c.db.execute("SELECT * FROM reports"))) == 1


@pytest.mark.parametrize("fail", [500, 401, OSError("network is down")])
def test_a_failing_github_never_loses_the_report(built, fail):
    c, result = report(built, FakeGitHub(fail=fail))
    assert result == (200, {"ok": True}) and len(run(c.db.execute("SELECT * FROM reports"))) == 1


def test_issues_stop_at_the_daily_cap_but_reports_are_still_saved(built, monkeypatch):
    monkeypatch.setattr(config, "REPORT_ISSUES_PER_DAY", 2)
    fake, db = FakeGitHub(), SQLiteDatabase(":memory:")
    for i in range(4):  # from different visitors: the cap is for everyone together
        assert report(built, fake, db=db, ip=f"10.0.0.{i}")[1] == (200, {"ok": True})
    assert len(fake.issues) == 2 and len(run(db.execute("SELECT * FROM reports"))) == 4


def test_without_a_token_no_issue_is_opened(built):
    c = ctx(built)
    assert c.github is None
    assert call(c, "POST", "/api/report", {"question": "q?", "answer": REPLY})[0] == 200


def test_a_rejected_report_opens_no_issue(built):
    fake = FakeGitHub()
    assert report(built, fake, body={"question": "", "answer": REPLY})[1][0] == 400
    assert fake.calls == []


def test_what_the_visitor_sent_cannot_escape_its_code_block(built):
    """A report is whatever the visitor's browser sends: none of it may become links, mentions or
    formatting in the issue, whatever backticks or markdown it holds."""
    nasty = "```\n@someone [click](https://evil.example) <img src=x> #1\n````\n" + "x" * 300
    answer = {
        "status": "answered",
        "pc141": [{"text": nasty, "quote": nasty, "sources": [1, "2", {"n": 3}], "verified": True}],
        "laurier": "not a list",
        "unverified": nasty,
        "sources": [{"n": 1, "title": nasty, "section": "@team"}, "junk"],
    }
    fake = FakeGitHub()
    report(built, fake, body={"question": nasty[:200], "answer": answer, "comment": nasty})
    [issue] = fake.issues
    assert "\n" not in issue["title"] and "@someone" not in issue["title"] and "@​someone" in issue["title"]
    lines = fenced(issue["body"])
    for marker in ["@someone", "evil.example", "<img", "@team"]:
        hits = [inside for line, inside in lines if marker in line]
        assert hits and all(hits), marker
    assert max(len(line) for line, inside in lines if inside) <= 100  # wrapped: code blocks don't wrap on GitHub
    assert not lines[-1][1]  # every block is closed


def test_the_cap_counts_issues_apart_from_each_visitors_counts(built):
    fake, db = FakeGitHub(), SQLiteDatabase(":memory:")
    report(built, fake, db=db)
    rows = {(r["kind"], r["n"]) for r in run(db.execute("SELECT kind, n FROM usage"))}
    assert rows == {("report", 1), ("issue", 1)}
    assert run(db.execute("SELECT who FROM usage WHERE kind = 'issue'")) == [{"who": "everyone"}]
    # The next day's daily job clears it with the rest.
    async def start_build():
        pass

    run(api.daily(ctx(built, db=db, now=NOW + timedelta(days=1)), start_build))
    assert run(db.execute("SELECT * FROM usage")) == []
