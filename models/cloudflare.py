"""Workers AI, and the Cloudflare REST API that storage/cloudflare.py also uses.

WorkersAI turns the three model calls into Workers AI requests. It runs them through a `run`
function: over HTTPS here (http_models, for the indexer and app.py), or through the Worker's AI
binding (cloudflare/worker.py), so both send exactly the same requests.

Credentials: PC141_API_TOKEN from the environment (or a .env file), else CLOUDFLARE_API_TOKEN,
else the token `npx wrangler login` saved. The account is config.CLOUDFLARE_ACCOUNT_ID.
PC141_API_TOKEN comes first because Workers Builds sets CLOUDFLARE_API_TOKEN to its own deploy
token, which can't use Workers AI or KV.
"""
import asyncio
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import OutOfQuota

API = "https://api.cloudflare.com/client/v4"


def quota_error(message):
    """Workers AI error 4006: the account's daily free allowance (10,000 neurons) is used up."""
    return "4006" in message or "daily free allocation" in message


class WorkersAI:
    """models.Models on Workers AI. `run(model, inputs)` is an async call returning the result dict."""

    def __init__(self, run, names):
        self.run = run
        self.name = dict(names)

    async def embed(self, texts):
        # One text per call: in a batch, padding changes a short text's mean-pooled vector
        # (cosine 0.96 to its own vector), and questions are always embedded alone.
        limit = asyncio.Semaphore(6)

        async def one(text):
            async with limit:
                return (await self.run(self.name["embed"], {"text": [text], "pooling": "mean"}))["data"][0]

        return list(await asyncio.gather(*map(one, texts)))

    async def rerank(self, query, texts):
        if not texts:
            return []
        inputs = {"query": query, "contexts": [{"text": t} for t in texts], "top_k": len(texts)}
        scores = [0.0] * len(texts)
        for r in (await self.run(self.name["rerank"], inputs))["response"]:
            scores[r["id"]] = r["score"]
        return scores

    async def generate(self, system, user, schema, temperature=0.1, max_tokens=1200):
        inputs = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}},
            "temperature": temperature,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},  # thinking would spend the allowance
        }
        try:
            result = await self.run(self.name["generate"], inputs)
        except OutOfQuota:
            raise
        except Exception:
            result = await self.run(self.name["generate"], inputs)  # one retry for a transient error
        return result.get("response") or result["choices"][0]["message"]["content"]


# --- REST API -------------------------------------------------------------------------------


def load_dotenv(path=Path(__file__).resolve().parent.parent / ".env"):
    """KEY=value lines from .env into the environment (variables already set win)."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def api_token():
    load_dotenv()
    for name in ("PC141_API_TOKEN", "CLOUDFLARE_API_TOKEN"):
        if token := os.environ.get(name):
            return token
    for config in [
        Path(os.environ.get("APPDATA") or "~") / "xdg.config" / ".wrangler" / "config" / "default.toml",
        Path.home() / ".config" / ".wrangler" / "config" / "default.toml",
        Path.home() / "Library" / "Preferences" / ".wrangler" / "config" / "default.toml",
    ]:
        if config.exists() and (m := re.search(r'oauth_token\s*=\s*"([^"]+)"', config.read_text())):
            return m.group(1)
    raise RuntimeError("No Cloudflare credentials: set PC141_API_TOKEN (or put it in .env), or run `npx wrangler login`.")


def api_request(method, path, body=None, content_type="application/json", raw=False):
    """A Cloudflare REST API call under the account: the parsed `result`, or the raw bytes.
    Returns None for 404 (a missing KV key)."""
    import config

    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    elif isinstance(body, str):
        body = body.encode()
    headers = {"Authorization": f"Bearer {api_token()}", "User-Agent": "pc141-assistant/2.0"}  # Cloudflare blocks urllib's own agent
    if body is not None:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"{API}/accounts/{config.CLOUDFLARE_ACCOUNT_ID}{path}", data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180) as res:
            data = res.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        detail = e.read().decode(errors="replace")[:500]
        if quota_error(detail):
            raise OutOfQuota(detail) from e
        if e.code in (401, 403) and not (os.environ.get("PC141_API_TOKEN") or os.environ.get("CLOUDFLARE_API_TOKEN")):
            detail += " (the wrangler login token may have expired: run `npx wrangler whoami` to refresh it)"
        raise RuntimeError(f"Cloudflare API {method} {path.split('?')[0]}: HTTP {e.code}: {detail}") from e
    return data if raw else json.loads(data)["result"]


async def http_run(model, inputs):
    return await asyncio.to_thread(api_request, "POST", f"/ai/run/{model}", inputs)


def http_models():
    import config

    return WorkersAI(http_run, config.CLOUDFLARE_MODELS)
