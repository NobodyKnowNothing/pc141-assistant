"""The assistant's HTTP API, shared by cloudflare/worker.py and app.py so both behave the same.

  POST /api/ask     {"question": "...", "retrieveOnly": false} -> the checked answer and sources
  POST /api/report  {"question": "...", "answer": {...}, "comment": "..."} -> saves a wrong answer
                    (and opens a GitHub issue for it when the host sets up api/github.py)
  GET  /api/status  what's indexed, the last build, warnings, and how many reports are waiting

Each visitor may ask config.QUESTIONS_PER_IP_PER_DAY questions per UTC day (when the Workers AI
allowance also resets). Questions are not logged; only reported answers are kept.
"""
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

import config
from models import OutOfQuota
from rag import answer


@dataclass
class Context:
    corpus: object  # rag.Corpus
    models: object  # models.Models
    db: object  # storage.Database
    store: object  # storage.Store, for the last build attempt
    ip: str = ""
    exempt: bool = False  # no per-IP limit (requests from the server itself, e.g. evaluation)
    github: object = None  # api.github.GitHub, to open an issue per report (None: reports stay in the database only)
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def next_reset(now):
    return datetime.combine(now.date() + timedelta(days=1), time(0), timezone.utc).isoformat()


async def count(ctx, kind, everyone=False):
    """This visitor's count of `kind` today (or everyone's), including this one. The IP is stored
    only as a hash."""
    day = ctx.now.date().isoformat()
    who = "everyone" if everyone else hashlib.sha256(f"{day}|{ctx.ip}".encode()).hexdigest()[:32]
    rows = await ctx.db.execute(
        "INSERT INTO usage (who, day, kind, n) VALUES (?, ?, ?, 1) ON CONFLICT (who, day, kind) DO UPDATE SET n = n + 1 RETURNING n",
        (who, day, kind),
    )
    return rows[0]["n"]


def parse(body):
    try:
        data = json.loads(body or "")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def ask(ctx, body):
    data = parse(body)
    question = data.get("question") if data else None
    if not isinstance(question, str) or not 0 < len(question.strip()) <= config.MAX_QUESTION_CHARS:
        return 400, {"error": "bad_request", "detail": f'POST {{"question": "..."}} with 1 to {config.MAX_QUESTION_CHARS} characters'}
    if not ctx.exempt and await count(ctx, "ask") > config.QUESTIONS_PER_IP_PER_DAY:
        return 429, {"error": "ip_limit", "limit": config.QUESTIONS_PER_IP_PER_DAY, "resets": next_reset(ctx.now)}
    try:
        return 200, await answer(question.strip(), ctx.corpus, ctx.models, retrieve_only=data.get("retrieveOnly") is True)
    except OutOfQuota:
        return 429, {"error": "daily_limit", "resets": next_reset(ctx.now)}
    except Exception as e:  # a model call failed
        return 502, {"error": "model_error", "detail": f"{type(e).__name__}: {e}"[:500]}


async def report(ctx, body):
    data = parse(body)
    question, reply, comment = (data or {}).get("question"), (data or {}).get("answer"), (data or {}).get("comment", "")
    reply_json = json.dumps(reply, ensure_ascii=False) if isinstance(reply, dict) else ""
    if not (isinstance(question, str) and 0 < len(question) <= config.MAX_QUESTION_CHARS and reply_json and len(reply_json) <= config.MAX_REPORT_CHARS and isinstance(comment, str) and len(comment) <= 2000):
        return 400, {"error": "bad_request", "detail": 'POST {"question": "...", "answer": {...}, "comment": "..."}'}
    if not ctx.exempt and await count(ctx, "report") > config.REPORTS_PER_IP_PER_DAY:
        return 429, {"error": "ip_limit", "limit": config.REPORTS_PER_IP_PER_DAY, "resets": next_reset(ctx.now)}
    saved = {"created": ctx.now.isoformat(timespec="seconds"), "question": question, "comment": comment.strip(), "index_built": ctx.corpus.manifest.get("built")}
    [row] = await ctx.db.execute(
        "INSERT INTO reports (created, question, answer, comment, index_built) VALUES (?, ?, ?, ?, ?) RETURNING id",
        (saved["created"], question, reply_json, saved["comment"], saved["index_built"]),
    )
    if ctx.github:
        print(f"Report {row['id']}: GitHub issue {await report_issue(ctx, {**saved, 'id': row['id'], 'answer': reply})}", flush=True)
    return 200, {"ok": True}


async def report_issue(ctx, saved):
    """Opens the report's GitHub issue (api/github.py). Never fails the report: it's already saved."""
    try:
        if await count(ctx, "issue", everyone=True) > config.REPORT_ISSUES_PER_DAY:
            return f"not opened: today's {config.REPORT_ISSUES_PER_DAY} issues are already open (config.REPORT_ISSUES_PER_DAY)"
        return await ctx.github.open_issue(saved)
    except Exception as e:
        return f"failed: {type(e).__name__}: {e}"[:500]


def laurier_due(manifest, today):
    """Laurier pages whose saved copy predates the current term (or that are missing)."""
    term = config.term_start(today)
    have = {p["id"]: p for p in manifest.get("laurier", [])}
    return [p["id"] for p in config.LAURIER_PAGES if p["id"] not in have or date.fromisoformat(have[p["id"]]["fetched"]) < term]


def calendar_ended(manifest, today):
    """The Academic Calendar edition in the index, if it has ended by today (the next one isn't
    published yet, or the last build couldn't find it); else None."""
    calendar = manifest.get("calendar") or {}
    return calendar if calendar.get("ends") and today > date.fromisoformat(calendar["ends"]) else None


async def last_build(ctx):
    try:
        return json.loads(await ctx.store.get("build") or "null")
    except Exception as e:  # the store is unreachable: /status still answers
        return {"ok": None, "error": f"couldn't read the last build: {e}"}


async def status(ctx):
    m = ctx.corpus.manifest
    today = ctx.now.date()
    build = await last_build(ctx)
    warnings = list(m.get("warnings", []))
    if build and build.get("ok") is False and build.get("time", "") > m["built"]:
        warnings.insert(0, f"The latest build ({build['time']}, commit {str(build.get('commit'))[:7]}) failed, so students still get the version built {m['built']}: {build.get('error')}")
    if ended := calendar_ended(m, today):
        warnings.append(f"The {ended['year']} Academic Calendar ended on {ended['ends']}, and its next edition wasn't found on {config.CALENDAR_HOME}; the daily build looks again (see MAINTAINING.md).")
    if due := laurier_due(m, today):
        warnings.append(f"{len(due)} Laurier pages are from before this term; the next daily build refreshes them.")
    if m["sections"].get("unlabelled"):
        warnings.append(f"{m['sections']['unlabelled']} course sections are not labelled yet; the next daily build labels them.")
    try:
        [reports] = await ctx.db.execute("SELECT COUNT(*) AS n, MAX(created) AS last FROM reports")
    except Exception as e:
        reports = {"n": None, "error": str(e)}
    return 200, {
        "built": m["built"],
        "commit": m.get("commit"),
        "documents": m.get("documents", []),
        "laurier": m.get("laurier", []),
        "sections": m.get("sections", {}),
        "models": m.get("models", {}),
        "last_build": build,
        "reports": reports,
        "limits": {"questions_per_ip_per_day": config.QUESTIONS_PER_IP_PER_DAY, "resets": next_reset(ctx.now)},
        "warnings": warnings,
    }


async def handle(ctx, method, path, body=""):
    """(HTTP status, JSON-able body) for one request."""
    path = "/" + path.strip("/")
    if path == "/api/ask" and method == "POST":
        return await ask(ctx, body)
    if path == "/api/report" and method == "POST":
        return await report(ctx, body)
    if path == "/api/status" and method == "GET":
        return await status(ctx)
    return 404, {"error": "not_found", "detail": "POST /api/ask, POST /api/report or GET /api/status"}


async def daily(ctx, start_build):
    """Once a day: forget yesterday's per-IP counts, and start a build if one is needed (the last
    one failed, Laurier pages are due for this term, the Academic Calendar has ended so the next
    edition is looked for, or sections are waiting for labels)."""
    await ctx.db.execute("DELETE FROM usage WHERE day < ?", (ctx.now.date().isoformat(),))
    m = ctx.corpus.manifest
    build = await last_build(ctx)
    reasons = []
    if build and build.get("ok") is False and build.get("time", "") > m["built"]:
        reasons.append("the last build failed")
    if laurier_due(m, ctx.now.date()):
        reasons.append("Laurier pages are due for this term")
    if calendar_ended(m, ctx.now.date()):
        reasons.append("the Academic Calendar has ended")
    if m["sections"].get("unlabelled"):
        reasons.append("sections are waiting for labels")
    if reasons:
        await start_build()
    return reasons
