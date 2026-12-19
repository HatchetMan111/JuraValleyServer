"""SQLite-Zugriff (WAL, eine Verbindung pro Operation)."""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    risk_level TEXT NOT NULL DEFAULT 'unbekannt',
    score INTEGER,
    summary TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS module_state (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    message TEXT,
    url TEXT,
    config TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS law_toc (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    xml_url TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at REAL NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=20, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db() -> None:
    config.ensure_dirs()
    with connect() as con:
        con.executescript(SCHEMA)


def query(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    with connect() as con:
        row = con.execute(sql, params).fetchone()
    return dict(row) if row else None


def execute(sql: str, params: tuple | list = ()) -> int:
    with connect() as con:
        cur = con.execute(sql, params)
        con.commit()
        return cur.lastrowid or 0


def cache_get(key: str) -> Any | None:
    row = one("SELECT value, expires_at FROM cache WHERE key = ?", (key,))
    if not row:
        return None
    if row["expires_at"] < time.time():
        execute("DELETE FROM cache WHERE key = ?", (key,))
        return None
    try:
        return json.loads(row["value"])
    except Exception:
        return None


def cache_set(key: str, value: Any, ttl: int = 3600) -> None:
    payload = json.dumps(value, ensure_ascii=False)
    execute(
        "INSERT INTO cache(key, value, expires_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, expires_at = excluded.expires_at",
        (key, payload, time.time() + ttl),
    )
