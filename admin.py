"""Maintenance commands. Uses config.STATE (Cloudflare now, local later).

    python admin.py reports [--all]     answers students marked wrong (default: the last 30 days)
    python admin.py delete-report ID    after dealing with one
    python admin.py build-status        the last build attempt
    python admin.py copy-state          copy labels, the index and reports from Cloudflare to state/
                                        (once, when moving to the local server: see MAINTAINING.md)
"""
import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone

import storage


async def reports(show_all):
    db = storage.database()
    since = "" if show_all else (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    rows = await db.execute("SELECT * FROM reports WHERE created >= ? ORDER BY created", (since,))
    if not rows:
        print("No reports." if show_all else "No reports in the last 30 days (--all shows older ones).")
    for r in rows:
        answer = json.loads(r["answer"])
        print(f"\n#{r['id']}  {r['created']}  (index built {r['index_built']})")
        print(f"Q: {r['question']}")
        if r["comment"]:
            print(f"Student's note: {r['comment']}")
        for claim in answer.get("pc141", []) + answer.get("laurier", []):
            mark = "" if claim.get("verified") else "  [not verified]"
            print(f"  - {claim.get('text')}  {claim.get('sources')}{mark}")
        if answer.get("unverified"):
            print(f"  ({answer['unverified']})")
        cited = {n for c in answer.get("pc141", []) + answer.get("laurier", []) for n in c.get("sources", [])}
        for s in answer.get("sources", []):
            if s.get("n") in cited:
                print(f"    [{s['n']}] {s.get('title')} > {s.get('section')}")


async def copy_state():
    src, dst = storage.store("cloudflare"), storage.store("local")
    for key in ("labels", "index", "build"):
        value = await src.get(key)
        if value is not None:
            await dst.put(key, value)
            print(f"copied {key} ({len(value) / 1e6:.1f} MB)")
    rows = await storage.database("cloudflare").execute("SELECT * FROM reports ORDER BY id")
    db = storage.database("local")
    for r in rows:
        await db.execute("INSERT OR IGNORE INTO reports (id, created, question, answer, comment, index_built) VALUES (?, ?, ?, ?, ?, ?)", tuple(r[k] for k in ("id", "created", "question", "answer", "comment", "index_built")))
    print(f"copied {len(rows)} reports")


async def main():
    ap = argparse.ArgumentParser(prog="python admin.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("reports").add_argument("--all", action="store_true")
    sub.add_parser("delete-report").add_argument("id", type=int)
    sub.add_parser("build-status")
    sub.add_parser("copy-state")
    args = ap.parse_args()
    if args.cmd == "reports":
        await reports(args.all)
    elif args.cmd == "delete-report":
        await storage.database().execute("DELETE FROM reports WHERE id = ?", (args.id,))
        print(f"deleted report {args.id}")
    elif args.cmd == "build-status":
        print(json.dumps(json.loads(await storage.store().get("build") or "null"), indent=2))
    elif args.cmd == "copy-state":
        await copy_state()


asyncio.run(main())
