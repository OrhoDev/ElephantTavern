"""Open SQLite with one connection policy for file, :memory:, and URI targets."""

from __future__ import annotations

import sqlite3
import threading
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


_held: sqlite3.Connection | None = None
_held_lock = threading.Lock()


def hold_open(path: Any) -> None:
    """Keep one idle connection to the stories file while the app runs.

    Whenever the last connection closes, SQLite copies its log back and deletes its
    side files. A turn opens the file far over a hundred times, and on Windows that
    clearing up costs about half a second per reply. A missing or damaged file is
    left alone: backups report it, and the app has to start.
    """
    global _held
    let_go()
    if not Path(str(path)).is_file():
        return
    conn = None
    try:
        conn = connect_sqlite(path)
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()  # it counts as open from the first read
    except sqlite3.Error:
        if conn is not None:
            conn.close()
        return
    with _held_lock:
        _held = conn


def write_back() -> None:
    """Copy the log into the stories file, so that a power cut costs no finished turn."""
    with _held_lock:
        if _held is not None:
            try:
                _held.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
            except sqlite3.Error:
                pass  # Something else is busy with it. The next turn does it.


def let_go() -> None:
    global _held
    with _held_lock:
        if _held is not None:
            _held.close()
            _held = None
