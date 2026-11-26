"""THROWAWAY: the Workers Builds build command (also runs on a laptop).

    python cloudflare/build.py

1. If a newer commit is already on the branch, skip: its own build will include this one.
2. Build index/ (python -m indexer --record: a failure is shown on /status; with the build
   variable REFRESH_LAURIER=1, every Laurier page is fetched again).
3. Copy the Worker's code and index/ into cloudflare/dist/ for `wrangler deploy`.

cloudflare/deploy.py then deploys dist/ (or does nothing if this build was skipped).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "cloudflare" / "dist"
SKIP = DIST / "SKIP"
# What the Worker needs: the answering code, the API, Workers AI and config. Not the indexer.
CODE = ["rag", "api", "config.py", "models/__init__.py", "models/cloudflare.py"]


def newer_commit():
    """The branch's head if it's newer than the commit checked out here (Workers Builds only).

    Compares against `git rev-parse HEAD`, not WORKERS_CI_COMMIT_SHA: in a deploy-hook build
    that variable isn't the commit being built, which made every daily build skip itself."""
    branch = os.environ.get("WORKERS_CI_BRANCH")
    if not (os.environ.get("WORKERS_CI") and branch):
        return None
    git = lambda *args: subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.split()
    try:
        here, remote = git("rev-parse", "HEAD"), git("ls-remote", "origin", f"refs/heads/{branch}")
    except (OSError, subprocess.SubprocessError):
        return None
    print(f"Building {here[:1]} ({os.environ.get('WORKERS_CI_COMMIT_SHA')!r} per Workers Builds); {branch} is at {remote[:1]}")
    return remote[0] if here and remote and remote[0] != here[0] else None


def prepare():
    shutil.rmtree(DIST, ignore_errors=True)
    DIST.mkdir(parents=True)
    shutil.copy(ROOT / "cloudflare" / "worker.py", DIST / "worker.py")
    for item in CODE:
        src, dst = ROOT / item, DIST / item
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy(src, dst)
    shutil.copytree(ROOT / "index", DIST / "index")


def main():
    if head := newer_commit():
        shutil.rmtree(DIST, ignore_errors=True)
        DIST.mkdir(parents=True)
        SKIP.write_text(f"Skipped: {head[:7]} is newer on this branch, and its build includes this commit.\n")
        print(SKIP.read_text())
        return 0
    # The build variable REFRESH_LAURIER=1 re-fetches every Laurier page (remove it afterwards).
    refresh = ["--refresh-laurier"] if os.environ.get("REFRESH_LAURIER") == "1" else []
    code = subprocess.run([sys.executable, "-m", "indexer", "--record", *refresh], cwd=ROOT).returncode
    if code:
        return code
    prepare()
    print(f"Prepared {DIST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
