"""Workers KV and D1 over Cloudflare's REST API, for the indexer and admin.py.

The Worker itself uses its KV and D1 bindings instead (cloudflare/worker.py).
"""
import asyncio
import urllib.parse

from models.cloudflare import api_request


class KVStore:
    def __init__(self, namespace_id):
        self.base = f"/storage/kv/namespaces/{namespace_id}/values/"

    async def get(self, key):
        data = await asyncio.to_thread(api_request, "GET", self.base + urllib.parse.quote(key, safe=""), raw=True)
        return None if data is None else data.decode("utf-8")

    async def put(self, key, value):
        await asyncio.to_thread(api_request, "PUT", self.base + urllib.parse.quote(key, safe=""), value, "text/plain; charset=utf-8")


class D1Database:
    def __init__(self, database_id):
        self.path = f"/d1/database/{database_id}/query"

    async def execute(self, sql, params=()):
        result = await asyncio.to_thread(api_request, "POST", self.path, {"sql": sql, "params": list(params)})
        return result[0].get("results") or []
