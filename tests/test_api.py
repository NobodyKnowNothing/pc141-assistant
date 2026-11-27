"""The HTTP API shared by the Worker and app.py: limits, reports, status, the daily job."""
import json
from datetime import datetime, timedelta, timezone

import api
import config
from rag import Corpus
from storage.local import SQLiteDatabase

import pytest

from .conftest import PAGES, FakeModels, MemoryStore, run


@pytest.fixture(autouse=True)
def fixture_pages(monkeypatch):
    monkeypatch.setattr(config, "LAURIER_PAGES", PAGES)

NOW = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)
REPLY = {"status": "answered", "pc141": [{"text": "Attendance is mandatory.", "quote": "Attendance at all labs is mandatory.", "sources": [1]}], "laurier": [], "unverified": ""}


def ctx(built, ip="1.2.3.4", db=None, models=None, store=None, now=NOW, exempt=False):
    out, _, _ = built
    return api.Context(corpus=Corpus(out), models=models or FakeModels(reply=REPLY), db=db or SQLiteDatabase(":memory:"), store=store or MemoryStore(), ip=ip, now=now, exempt=exempt)


def call(c, method, path, body=None):
    return run(api.handle(c, method, path, json.dumps(body) if body is not None else ""))


def test_a_question_gets_a_checked_answer(built):
    status, out = call(ctx(built), "POST", "/api/ask", {"question": "Do I have to attend labs?"})
    assert status == 200 and out["status"] == "answered" and out["pc141"][0]["verified"]


def test_bad_requests_are_rejected_without_counting(built):
    c = ctx(built)
    for body in [None, {"question": ""}, {"question": "x" * 501}, {"question": 5}, ["not", "an", "object"]]:
        assert call(c, "POST", "/api/ask", body)[0] == 400
    assert run(c.db.execute("SELECT * FROM usage")) == []
    assert call(c, "GET", "/api/nowhere")[0] == 404


def test_each_ip_gets_ten_questions_a_utc_day(built):
    db = SQLiteDatabase(":memory:")
    c = ctx(built, db=db)
    codes = [call(c, "POST", "/api/ask", {"question": "attendance?", "retrieveOnly": True})[0] for _ in range(config.QUESTIONS_PER_IP_PER_DAY + 1)]
    assert codes == [200] * config.QUESTIONS_PER_IP_PER_DAY + [429]
    status, out = call(c, "POST", "/api/ask", {"question": "attendance?"})
    assert out == {"error": "ip_limit", "limit": 10, "resets": "2026-11-21T00:00:00+00:00"}
    assert call(ctx(built, ip="5.6.7.8", db=db), "POST", "/api/ask", {"question": "attendance?"})[0] == 200
    assert call(ctx(built, db=db, now=NOW + timedelta(hours=10)), "POST", "/api/ask", {"question": "attendance?"})[0] == 200  # a new UTC day
    assert call(ctx(built, db=db, exempt=True), "POST", "/api/ask", {"question": "attendance?"})[0] == 200
    # The address itself is never stored.
    assert "1.2.3.4" not in json.dumps(run(db.execute("SELECT * FROM usage")))


def test_running_out_of_allowance_is_a_429_with_the_reset_time(built):
    class Spent(FakeModels):
        async def embed(self, texts):
            from models import OutOfQuota

            raise OutOfQuota("4006")

    status, out = call(ctx(built, models=Spent()), "POST", "/api/ask", {"question": "attendance?"})
    assert status == 429 and out == {"error": "daily_limit", "resets": "2026-11-21T00:00:00+00:00"}


def test_a_wrong_answer_report_is_kept_and_counted_on_status(built):
    c = ctx(built)
    body = {"question": "Do I have to attend labs?", "answer": REPLY, "comment": "It's optional now"}
    assert call(c, "POST", "/api/report", body) == (200, {"ok": True})
    [row] = run(c.db.execute("SELECT * FROM reports"))
    assert row["question"] == body["question"] and json.loads(row["answer"]) == REPLY and row["comment"] == "It's optional now"
    assert row["index_built"] == c.corpus.manifest["built"]
    assert call(c, "GET", "/api/status")[1]["reports"]["n"] == 1
    assert call(c, "POST", "/api/report", {"question": "x", "answer": "not an object"})[0] == 400
    assert call(c, "POST", "/api/report", {**body, "answer": {"x": "y" * config.MAX_REPORT_CHARS}})[0] == 400


def test_status_shows_the_documents_and_a_failed_later_build(built):
    store = MemoryStore()
    c = ctx(built, store=store)
    status, out = call(c, "GET", "/api/status")
    assert status == 200 and [d["file"] for d in out["documents"]] == ["PC141 Lab Manual.pdf", "PC141 Lab Syllabus.pdf"] and out["warnings"] == []
    store.data["build"] = json.dumps({"ok": False, "time": "2099-01-01T00:00:00+00:00", "commit": "abc1234def", "error": "RuntimeError: boom"})
    warning = call(c, "GET", "/api/status")[1]["warnings"][0]
    assert "latest build" in warning and "abc1234" in warning and "boom" in warning


def test_status_warns_when_the_calendar_year_is_over_and_pages_are_due(built):
    later = datetime(2028, 1, 5, tzinfo=timezone.utc)  # the fixture's 2026/27 Calendar ended 2027-08-31
    warnings = " ".join(call(ctx(built, now=later), "GET", "/api/status")[1]["warnings"])
    assert "Academic Calendar ended" in warnings and "Laurier pages are from before this term" in warnings


def test_the_daily_job_clears_old_counts_and_builds_only_when_needed(built):
    db = SQLiteDatabase(":memory:")
    run(db.execute("INSERT INTO usage VALUES ('a', '2026-11-19', 'ask', 3), ('b', '2026-11-20', 'ask', 1)"))
    builds = []

    async def start_build():
        builds.append(1)

    # The fixture's Laurier pages were fetched for the current (fall) term: nothing to do.
    assert run(api.daily(ctx(built, db=db), start_build)) == [] and builds == []
    assert [r["day"] for r in run(db.execute("SELECT day FROM usage"))] == ["2026-11-20"]
    # A new term: the pages are due.
    winter = datetime(2027, 1, 2, 8, tzinfo=timezone.utc)
    assert run(api.daily(ctx(built, db=db, now=winter), start_build)) == ["Laurier pages are due for this term"] and builds == [1]
    # The Calendar has ended and the next edition wasn't found: look again every day.
    september = datetime(2027, 9, 2, 8, tzinfo=timezone.utc)
    assert "the Academic Calendar has ended" in run(api.daily(ctx(built, db=db, now=september), start_build))
    # A failed build after the live one is retried.
    store = MemoryStore()
    store.data["build"] = json.dumps({"ok": False, "time": "2099-01-01T00:00:00+00:00", "error": "x"})
    assert "the last build failed" in run(api.daily(ctx(built, db=db, store=store), start_build))
