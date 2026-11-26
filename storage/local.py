"""Local storage: files in state/ for the Store, SQLite in state/app.db for the Database."""
import asyncio
import re
import sqlite3
import threading
from pathlib import Path

from . import SCHEMA

STATE_DIR = Path(__file__).resolve().parent.parent / "state"


class LocalStore:
    def __init__(self, folder=STATE_DIR):
        self.folder = Path(folder)

    def _path(self, key):
        return self.folder / (re.sub(r"[^\w.-]", "_", key) + ".json")

    async def get(self, key):
        path = self._path(key)
        return path.read_text(encoding="utf-8") if path.exists() else None

    async def put(self, key, value):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._path(key).with_suffix(".tmp")
        tmp.write_text(value, encoding="utf-8")
        tmp.replace(self._path(key))  # never leave a half-written file


class SQLiteDatabase:
    def __init__(self, path=STATE_DIR / "app.db"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.lock = threading.Lock()

    async def execute(self, sql, params=()):
        with self.lock:
            rows = self.conn.execute(sql, tuple(params)).fetchall()
            self.conn.commit()
        return [dict(r) for r in rows]
