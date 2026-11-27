"""THROWAWAY: the Cloudflare Worker. Connects api/ to Cloudflare's bindings and HTTP.

  AI     Workers AI (models.cloudflare.WorkersAI, through the binding)
  STATE  Workers KV: the last build attempt, shown on /status
  DB     D1: per-IP question counts and "This answer is wrong" reports

cloudflare/build.py copies this file, rag/, api/, models/, config.py and index/ into
cloudflare/dist/, which is what `wrangler deploy` uploads. Once a day (the cron in
wrangler.jsonc) it clears old counts and, if a build is needed, calls the Workers Builds deploy
hook (the DEPLOY_HOOK_URL secret). With the REPORTS_GITHUB_TOKEN secret set, each report also
opens a GitHub issue (api/github.py).
"""
import json
from pathlib import Path

from js import Object, fetch as js_fetch
from pyodide.ffi import JsException, to_js
from workers import Response, WorkerEntrypoint

import api
import config
from api.github import GitHub
from models import OutOfQuota
from models.cloudflare import WorkersAI, quota_error
from rag import Corpus

CORPUS = Corpus(Path(__file__).parent / "index")  # loaded at deploy time, into the Worker's snapshot
LOCAL_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000"]


def js(value):
    return to_js(value, dict_converter=Object.fromEntries)


def binding_runner(ai):
    async def run(model, inputs):
        try:
            result = await ai.run(model, js(inputs))
        except JsException as e:
            if quota_error(str(e)):
                raise OutOfQuota(str(e)) from e
            raise
        return result.to_py()

    return run


class KV:
    def __init__(self, kv):
        self.kv = kv

    async def get(self, key):
        value = await self.kv.get(key)
        return value if isinstance(value, str) else None

    async def put(self, key, value):
        await self.kv.put(key, value)


async def http_request(method, url, headers, body=None):
    """api.github's `request`, through the Worker's fetch."""
    init = {"method": method, "headers": headers}
    if body is not None:
        init["body"] = body
    res = await js_fetch(url, js(init))
    return res.status, await res.text()


class D1:
    def __init__(self, db):
        self.db = db

    async def execute(self, sql, params=()):
        result = await self.db.prepare(sql).bind(*params).all()
        return result.to_py().get("results") or []


class Default(WorkerEntrypoint):
    def context(self, request=None):
        ip = request.headers.get("CF-Connecting-IP") if request else ""
        token = getattr(self.env, "REPORTS_GITHUB_TOKEN", None)
        return api.Context(
            corpus=CORPUS,
            models=WorkersAI(binding_runner(self.env.AI), config.CLOUDFLARE_MODELS),
            db=D1(self.env.DB),
            store=KV(self.env.STATE),
            ip=ip or "",
            github=GitHub(str(token), http_request, config.GITHUB_REPO) if token else None,
        )

    async def fetch(self, request):
        origin = request.headers.get("Origin")
        allowed = [config.SITE_URL, *LOCAL_ORIGINS]
        headers = {
            "Access-Control-Allow-Origin": origin if origin in allowed else config.SITE_URL,
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Vary": "Origin",
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        }
        if request.method == "OPTIONS":
            return Response(None, status=204, headers=headers)
        if origin and origin not in allowed:
            return Response(json.dumps({"error": "origin_not_allowed"}), status=403, headers=headers)
        path = "/" + str(request.url).split("://", 1)[-1].split("/", 1)[-1].split("?")[0]
        body = await request.text() if request.method == "POST" else ""
        status, out = await api.handle(self.context(request), request.method, path, body)
        return Response(json.dumps(out, ensure_ascii=False), status=status, headers=headers)

    async def scheduled(self, *args):
        async def start_build():
            hook = getattr(self.env, "DEPLOY_HOOK_URL", None)
            if hook:
                await js_fetch(str(hook), js({"method": "POST"}))

        reasons = await api.daily(self.context(), start_build)
        print(json.dumps({"daily": reasons or "nothing to rebuild"}))
