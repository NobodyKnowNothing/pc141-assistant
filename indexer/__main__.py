"""Build the index:  python -m indexer [--refresh-laurier] [--from-scratch] [--record]

  --refresh-laurier  re-fetch every Laurier page now, not only those older than this term
  --from-scratch     ignore the previous index (labels are still reused from the state store)
  --record           save a failure to the state store's "build" entry, shown on /status
                     (the Cloudflare build does this; the deploy step records success)

Uses config.MODELS for the models and config.STATE for the state store. Writes index/.
"""
import argparse
import asyncio
import sys
import traceback

import models
import storage

from .build import build, record


async def main(argv):
    ap = argparse.ArgumentParser(prog="python -m indexer", description=__doc__.split("\n")[0])
    ap.add_argument("--refresh-laurier", action="store_true")
    ap.add_argument("--from-scratch", action="store_true")
    ap.add_argument("--record", action="store_true")
    args = ap.parse_args(argv)
    store = storage.store()
    try:
        await build(models.load(), store, refresh_laurier=args.refresh_laurier, from_scratch=args.from_scratch)
    except Exception as e:
        traceback.print_exc()
        if args.record:
            await record(store, False, stage="index", error=f"{type(e).__name__}: {e}"[:2000])
        return 1
    return 0


sys.exit(asyncio.run(main(sys.argv[1:])))
