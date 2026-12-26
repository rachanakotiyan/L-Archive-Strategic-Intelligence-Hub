"""Append-only audit trail: who looked at what, and when.

Lives in its own SQLite file (config.AUDIT_DB) so rebuilding the crime database never
erases it. Writes never break the UI: a failed write is logged and the request continues.
For stricter compliance, change `log` to fail closed.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone

import pandas as pd

from larchive import config

log_ = logging.getLogger("larchive.audit")
SCHEMA = """CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, username TEXT, role TEXT, ip TEXT,
    action TEXT NOT NULL, detail TEXT)"""


def _conn() -> sqlite3.Connection:
    path = config.AUDIT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.execute(SCHEMA)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts)")
    return conn


def _context() -> tuple[str | None, str | None, str | None]:
    try:
        from flask import g, has_request_context, request
        if has_request_context():
            u = getattr(g, "user", None)
            return (u.username if u else None, u.role if u else None, request.remote_addr)
    except Exception:  # pragma: no cover
        pass
    return None, None, None


def log(action: str, detail: str | dict = "", username: str | None = None, role: str | None = None, ip: str | None = None) -> None:
    if not config.AUDIT_ENABLED:
        return
    try:
        u, r, i = _context()
        if not isinstance(detail, str):
            detail = json.dumps(detail, default=str, separators=(",", ":"))
        with _conn() as conn:
            conn.execute("INSERT INTO audit_log (ts, username, role, ip, action, detail) VALUES (?,?,?,?,?,?)",
                         (datetime.now(timezone.utc).isoformat(timespec="seconds"), username or u, role or r, ip or i,
                          action, detail[:500]))
        conn.close()
    except Exception:
        log_.exception("audit write failed (action=%s)", action)


def recent(limit: int = 200, action: str | None = None) -> pd.DataFrame:
    try:
        conn = _conn()
        q, params = "SELECT ts, username, role, ip, action, detail FROM audit_log", ()
        if action:
            q, params = q + " WHERE action = ?", (action,)
        df = pd.read_sql_query(q + " ORDER BY id DESC LIMIT ?", conn, params=params + (limit,))
        conn.close()
        return df
    except Exception:
        log_.exception("audit read failed")
        return pd.DataFrame(columns=["ts", "username", "role", "ip", "action", "detail"])
