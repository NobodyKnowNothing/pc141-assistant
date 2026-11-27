"""The assistant as an ordinary web server: the website and the same API as the Cloudflare Worker.

    python app.py                                      # http://localhost:8000
    uvicorn app:app --host 127.0.0.1 --port 8000       # as a service, behind the HTTPS proxy (MAINTAINING.md)

It uses config.MODELS (Cloudflare's models for now, local models later) and keeps index/ current:
it builds the index at start if there is none, and every few minutes rebuilds it if a PDF in files/
changed, then once a day does what the Worker's daily cron does (Laurier pages each term, labels
left over). Questions from this machine itself aren't counted against the per-IP limit.

Its database (per-IP counts, reports) is state/app.db; build results go in state/ too. With the
REPORTS_GITHUB_TOKEN environment variable set, each report also opens a GitHub issue (api/github.py).
Needs: pip install -r requirements-dev.txt
"""
import asyncio
import hashlib
import json
import os
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import api
import config
import models
import storage
from api.github import GitHub
from indexer.build import FILES, INDEX, build, record
from rag import Corpus
from storage.local import LocalStore, SQLiteDatabase

ROOT = Path(__file__).resolve().parent
CHECK_EVERY = 300  # seconds between checks of files/
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def client_ip(host, forwarded):
    """The visitor's address, for the per-IP limit. Behind the HTTPS proxy it's the last entry of
    X-Forwarded-For, the one the proxy added: entries before it come from the visitor's own
    request, so anyone could put a new address there for every question."""
    return forwarded.split(",")[-1].strip() or host


async def http_request(method, url, headers, body=None):
    """api.github's `request`, with urllib in a thread."""

    def send():
        req = urllib.request.Request(url, data=body.encode() if body is not None else None, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, res.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace")

    return await asyncio.to_thread(send)


def fingerprint():
    """Changes whenever a file in files/ is added, removed or changed."""
    h = hashlib.sha256()
    for p in sorted(FILES.iterdir()):
        if p.is_file():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


class Server:
    def __init__(self):
        self.models = models.load()
        self.state = storage.store()  # labels and the seed index (config.STATE)
        self.own = LocalStore()  # this server's own build results
        self.db = SQLiteDatabase()
        self.corpus = Corpus(INDEX) if (INDEX / "manifest.json").exists() else None
        self.lock = asyncio.Lock()
        self.files = None
        token = os.environ.get("REPORTS_GITHUB_TOKEN")
        self.github = GitHub(token, http_request, config.GITHUB_REPO) if token else None

    async def rebuild(self, reason, refresh_laurier=False):
        async with self.lock:
            print(f"Rebuilding the index: {reason}", flush=True)
            files = fingerprint()
            try:
                # In its own thread and event loop, so reading PDFs doesn't hold up students' questions.
                corpus = await asyncio.to_thread(lambda: (asyncio.run(build(self.models, self.state, refresh_laurier=refresh_laurier)), Corpus(INDEX))[1])
                self.corpus = corpus  # swapped in only after the new index passed its checks
                self.files = files
                await record(self.own, True, built=self.corpus.manifest["built"], warnings=len(self.corpus.manifest["warnings"]))
            except Exception as e:
                print(f"Build failed, keeping the previous index: {e}", flush=True)
                await record(self.own, False, stage="index", error=f"{type(e).__name__}: {e}"[:2000])

    async def watch(self):
        last_daily = None
        while True:
            try:
                if fingerprint() != self.files:
                    await self.rebuild("files/ changed")
                today = datetime.now(timezone.utc).date()
                if last_daily != today and self.corpus:
                    last_daily = today

                    async def start_build():
                        await self.rebuild("daily check", refresh_laurier=False)

                    await api.daily(self.context(), start_build)
            except Exception as e:  # never let the watcher die
                print(f"Watcher error: {e}", flush=True)
            await asyncio.sleep(CHECK_EVERY)

    def context(self, request=None):
        host = request.client.host if request and request.client else ""
        forwarded = request.headers.get("x-forwarded-for", "") if request else ""
        return api.Context(
            corpus=self.corpus,
            models=self.models,
            db=self.db,
            store=self.own,
            ip=client_ip(host, forwarded),
            exempt=host in LOOPBACK and not forwarded,
            github=self.github,
        )


server = None


@asynccontextmanager
async def lifespan(_app):
    global server
    server = Server()
    if server.corpus is None:
        await server.rebuild("there is no index yet")
    # Otherwise the watcher's first check rebuilds once (cheap: unchanged sections are reused),
    # in case files/ changed while the server was stopped.
    task = asyncio.create_task(server.watch())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)


@app.get("/config.js")
def site_config():
    # The site calls this server's own /api, not the Cloudflare Worker (frontend/config.js).
    return Response('window.PC141_API = "";\n', media_type="text/javascript")


@app.api_route("/api/{path:path}", methods=["GET", "POST"])
async def api_route(path: str, request: Request):
    if server.corpus is None:
        return JSONResponse({"error": "not_ready", "detail": "The index is still being built."}, status_code=503)
    body = (await request.body()).decode("utf-8", errors="replace")
    status, out = await api.handle(server.context(request), request.method, f"/api/{path}", body)
    return JSONResponse(out, status_code=status, headers={"Cache-Control": "no-store"})


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="site")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
