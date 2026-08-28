"""Open SQLite with one connection policy for file, :memory:, and URI targets."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


def is_ephemeral_sqlite_target(path: Any) -> bool:
    s = str(path or "")
    if s == ":memory:":
        return True
    return s.startswith("file:") and "mode=memory" in s


def connect_sqlite(path: Any, *, timeout: float = 5.0) -> sqlite3.Connection:
    """
    Open a SQLite connection.

    File paths create parent dirs. ``:memory:`` and ``file:name?mode=memory&cache=shared``
    URIs stay in RAM (the URI form is shareable across connections in one process).
    """
    s = str(path)
    kwargs = {"timeout": timeout, "check_same_thread": False}
    if s.startswith("file:"):
        conn = sqlite3.connect(s, uri=True, **kwargs)
    else:
        if s != ":memory:":
            Path(s).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(s, **kwargs)
    conn.row_factory = sqlite3.Row
    if not is_ephemeral_sqlite_target(s):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:
            pass
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn
