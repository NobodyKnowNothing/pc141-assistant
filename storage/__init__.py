"""Where the assistant keeps what isn't in the repo, behind two small interfaces.

Store     key -> text. The indexer's state between builds:
            "labels"  every PC141 section's label, saved as they're made
            "index"   the last deployed index (seeds the next build, and is the backup)
            "build"   the last build attempt: when, which commit, ok or the error
Database  SQL (SQLite dialect). Per-IP question counts and "This answer is wrong" reports.

On Cloudflare these are Workers KV and D1 (the Worker uses its bindings; ordinary Python uses
storage/cloudflare.py over the REST API). Locally they are the state/ folder and state/app.db
(storage/local.py). config.STATE picks the backend for the indexer and admin.py; app.py always
uses local storage for its database.
"""
from pathlib import Path
from typing import Protocol

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8") if (Path(__file__).parent / "schema.sql").exists() else ""


class Store(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def put(self, key: str, value: str) -> None: ...


class Database(Protocol):
    async def execute(self, sql: str, params: tuple = ()) -> list[dict]:
        """Rows as dicts (empty for statements that return none)."""


def store(kind=None):
    import config

    kind = kind or config.STATE
    if kind == "cloudflare":
        from .cloudflare import KVStore

        return KVStore(config.KV_NAMESPACE_ID)
    if kind == "local":
        from .local import LocalStore

        return LocalStore()
    raise ValueError(f"config.STATE must be 'cloudflare' or 'local', not {kind!r}")


def database(kind=None):
    import config

    kind = kind or config.STATE
    if kind == "cloudflare":
        from .cloudflare import D1Database

        return D1Database(config.D1_DATABASE_ID)
    if kind == "local":
        from .local import SQLiteDatabase

        return SQLiteDatabase()
    raise ValueError(f"config.STATE must be 'cloudflare' or 'local', not {kind!r}")
