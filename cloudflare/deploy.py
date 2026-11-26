"""THROWAWAY: the Workers Builds deploy command (also runs on a laptop, after build.py).

    python cloudflare/deploy.py

Deploys cloudflare/dist/ with wrangler, then saves the result for /status ("build" in KV) and the
deployed index as the next build's starting point and backup ("index" in KV).
"""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import storage  # noqa: E402
from indexer.build import record  # noqa: E402
from indexer.output import to_bundle  # noqa: E402

DIST = ROOT / "cloudflare" / "dist"


async def main():
    if (DIST / "SKIP").exists():
        print((DIST / "SKIP").read_text())
        return 0
    if not (DIST / "index" / "manifest.json").exists():
        print("cloudflare/dist/ is empty: run python cloudflare/build.py first.")
        return 1
    store = storage.store("cloudflare")
    cmd = ["npx", "--yes", "wrangler@4", "deploy", "-c", "cloudflare/wrangler.jsonc"]
    # The account, so wrangler doesn't need a token that can list the user's accounts.
    env = {**os.environ, "CLOUDFLARE_ACCOUNT_ID": config.CLOUDFLARE_ACCOUNT_ID}
    code = subprocess.run(cmd, cwd=ROOT, env=env, shell=os.name == "nt").returncode
    manifest = json.loads((DIST / "index" / "manifest.json").read_text(encoding="utf-8"))
    if code:
        await record(store, False, stage="deploy", error=f"wrangler deploy exited with code {code}; see the build log")
        return code
    await store.put("index", to_bundle(DIST / "index"))
    await record(store, True, built=manifest["built"], warnings=len(manifest["warnings"]))
    print("Deployed, and saved the index and build result to KV.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
