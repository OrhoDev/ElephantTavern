"""
SQLite persistence for sessions and searchable turn text (WAL mode).

Replaces fragile whole-file JSON rewrite on every turn with a single DB transaction.
FTS5 indexes user_input + narration for fast history search (not full-text scan of JSON).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "saves" / "sessions.db"
LEGACY_JSON_DIR = ROOT / "saves"

_schema_ready = False


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    global _schema_ready
    if _schema_ready:
        return
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            world TEXT NOT NULL DEFAULT '',
            context_json TEXT NOT NULL,
            turn_log_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS session_turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            turn_no INTEGER NOT NULL,
            user_input TEXT,
            narration_text TEXT,
            created_at TEXT,
            UNIQUE(session_id, turn_no),
            FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_session_turns_session ON session_turns(session_id);

        CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
            session_id UNINDEXED,
            turn_no UNINDEXED,
            body,
            tokenize = 'unicode61 remove_diacritics 1'
        );

        CREATE TABLE IF NOT EXISTS narration_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            world TEXT NOT NULL,
            sentiment TEXT NOT NULL,
            user_input TEXT,
            narration_excerpt TEXT,
            note TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_nfb_world_sent ON narration_feedback(world, sentiment);
        """
    )
    conn.commit()
    _schema_ready = True


def _extract_narration_from_turn_entry(entry: Dict[str, Any]) -> str:
    """Best-effort narration text from persisted turn_log panel structure."""
    parts = []
    for p in entry.get("panels") or []:
        t = p.get("type")
        if t == "narration":
            parts.append(p.get("text") or "")
        elif t == "dialogue":
            sp = p.get("speaker") or ""
            tx = p.get("text") or ""
            parts.append(f'{sp}: "{tx}"')
    return "\n".join(x for x in parts if x).strip()


def persist_session(session_pkg: Dict[str, Any]) -> str:
    """
    Upsert full session document (same shape as legacy JSON root).
    Returns session_id.
    """
    meta = session_pkg.get("metadata") or {}
    session_id = meta.get("session_id")
    if not session_id:
        raise ValueError("metadata.session_id required")

    ctx = session_pkg.get("context") or {}
    turn_log = session_pkg.get("turn_log") or []
    world = str(meta.get("world") or "unknown")

    now = datetime.now().isoformat()
    created_at = meta.get("created_at") or now

    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute("SELECT created_at FROM sessions WHERE session_id = ?", (session_id,))
        row = cur.fetchone()
        if row:
            created_at = row["created_at"]

        conn.execute(
            """
            INSERT INTO sessions (session_id, world, context_json, turn_log_json, metadata_json, updated_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                world = excluded.world,
                context_json = excluded.context_json,
                turn_log_json = excluded.turn_log_json,
                metadata_json = excluded.metadata_json,
                updated_at = excluded.updated_at
            """,
            (
                session_id,
                world,
                json.dumps(ctx, default=str),
                json.dumps(turn_log, default=str),
                json.dumps(meta, default=str),
                now,
                created_at,
            ),
        )

        # Incremental turn rows + FTS
        cur = conn.execute(
            "SELECT COALESCE(MAX(turn_no), 0) FROM session_turns WHERE session_id = ?",
            (session_id,),
        )
        max_no = int(cur.fetchone()[0])
        for entry in turn_log:
            tno = int(entry.get("turn") or 0)
            if tno <= max_no:
                continue
            ui = (entry.get("user_input") or "").strip()
            nar = _extract_narration_from_turn_entry(entry)
            ts = entry.get("timestamp") or now
            conn.execute(
                """
                INSERT INTO session_turns (session_id, turn_no, user_input, narration_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, tno, ui, nar, ts),
            )
            body = f"{ui}\n{nar}".strip()
            if body:
                conn.execute(
                    "INSERT INTO turns_fts (session_id, turn_no, body) VALUES (?, ?, ?)",
                    (session_id, tno, body),
                )
        conn.commit()
    finally:
        conn.close()

    return session_id


def load_session(session_id: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT context_json, turn_log_json, metadata_json FROM sessions WHERE session_id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        return {
            "metadata": json.loads(row["metadata_json"]),
            "context": json.loads(row["context_json"]),
            "turn_log": json.loads(row["turn_log_json"]),
        }
    finally:
        conn.close()


def list_sessions_meta() -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT s.session_id, s.metadata_json, s.updated_at,
                   (SELECT COUNT(*) FROM session_turns t WHERE t.session_id = s.session_id) AS turn_rows
            FROM sessions s
            ORDER BY s.updated_at DESC
            """
        )
        out = []
        for r in cur.fetchall():
            try:
                meta = json.loads(r["metadata_json"])
            except Exception:
                meta = {}
            meta["turn_log_count"] = int(r["turn_rows"] or 0)
            meta.setdefault("session_id", r["session_id"])
            meta["updated_at"] = r["updated_at"]
            meta.setdefault("created_at", meta.get("created_at") or r["updated_at"])
            out.append(meta)
        return out
    finally:
        conn.close()


def delete_session(session_id: str) -> bool:
    conn = _connect()
    try:
        _ensure_schema(conn)
        try:
            from engine.memory_store import delete_session_memory

            delete_session_memory(session_id)
        except Exception:
            try:
                from memory_store import delete_session_memory  # type: ignore

                delete_session_memory(session_id)
            except Exception:
                pass
        conn.execute("DELETE FROM turns_fts WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM session_turns WHERE session_id = ?", (session_id,))
        cur = conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def search_turns(query: str, limit: int = 25) -> List[Dict[str, Any]]:
    """FTS5 search across stored turn bodies; returns session_id, turn_no, snippet."""
    q = (query or "").strip()
    if not q:
        return []
    # Token OR query; escape double-quotes in tokens
    tokens = [t for t in re.split(r"\s+", q) if len(t) > 0]
    if not tokens:
        return []
    fts_parts = []
    for t in tokens:
        safe = t.replace('"', '""')
        if len(safe) > 60:
            safe = safe[:60]
        fts_parts.append(f'"{safe}"')
    fts_q = " OR ".join(fts_parts)

    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT session_id, turn_no,
                   snippet(turns_fts, 2, '[', ']', '…', 24) AS snippet,
                   rank
            FROM turns_fts
            WHERE turns_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_q, limit),
        )
        return [dict(r) for r in cur.fetchall()]
    except sqlite3.OperationalError:
        # Fallback: substring search (no FTS syntax issues)
        like = f"%{tokens[0].replace('%', '\\%').replace('_', '\\_')}%"
        cur = conn.execute(
            """
            SELECT session_id, turn_no,
                   substr(user_input || ' ' || narration_text, 1, 200) AS snippet,
                   0 AS rank
            FROM session_turns
            WHERE user_input LIKE ? ESCAPE '\\' OR narration_text LIKE ? ESCAPE '\\'
            ORDER BY id DESC
            LIMIT ?
            """,
            (like, like, limit),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def add_narration_feedback(
    world: str,
    sentiment: str,
    user_input: str,
    narration_excerpt: str,
    note: str = "",
) -> int:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            INSERT INTO narration_feedback (world, sentiment, user_input, narration_excerpt, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                world or "",
                sentiment,
                (user_input or "")[:8000],
                (narration_excerpt or "")[:12000],
                (note or "")[:2000],
                datetime.now().isoformat(),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def recent_good_feedback_excerpts(world: str, limit: int = 3, max_chars: int = 420) -> List[str]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT narration_excerpt FROM narration_feedback
            WHERE world = ? AND sentiment = 'good'
            ORDER BY id DESC
            LIMIT ?
            """,
            (world or "", limit),
        )
        out = []
        for r in cur.fetchall():
            tx = (r[0] or "").strip()
            if len(tx) > max_chars:
                tx = tx[: max_chars - 3] + "…"
            if tx:
                out.append(tx)
        return out
    finally:
        conn.close()


def recent_bad_feedback_notes(world: str, limit: int = 3, max_chars: int = 280) -> List[str]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT COALESCE(NULLIF(note, ''), narration_excerpt) AS blob
            FROM narration_feedback
            WHERE world = ? AND sentiment = 'bad'
            ORDER BY id DESC
            LIMIT ?
            """,
            (world or "", limit),
        )
        out = []
        for r in cur.fetchall():
            tx = (r[0] or "").strip()
            if len(tx) > max_chars:
                tx = tx[: max_chars - 3] + "…"
            if tx:
                out.append(tx)
        return out
    finally:
        conn.close()


def import_legacy_json_files() -> int:
    """Import JSON saves from saves/*.json that are not yet in SQLite."""
    if not LEGACY_JSON_DIR.is_dir():
        return 0
    n = 0
    _c = _connect()
    try:
        _ensure_schema(_c)
    finally:
        _c.close()
    for fp in LEGACY_JSON_DIR.glob("*.json"):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            sid = (data.get("metadata") or {}).get("session_id")
            if not sid:
                continue
            conn = _connect()
            try:
                _ensure_schema(conn)
                if conn.execute(
                    "SELECT 1 FROM sessions WHERE session_id = ?", (sid,)
                ).fetchone():
                    continue
            finally:
                conn.close()
            persist_session(data)
            n += 1
        except Exception:
            continue
    return n


def load_legacy_json_file(session_id: str) -> Optional[Dict[str, Any]]:
    """Fallback when session_id not in DB."""
    fp = LEGACY_JSON_DIR / f"{session_id}.json"
    if not fp.is_file():
        return None
    try:
        with open(fp, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def delete_legacy_json_file(session_id: str) -> None:
    fp = LEGACY_JSON_DIR / f"{session_id}.json"
    if fp.is_file():
        try:
            fp.unlink()
        except OSError:
            pass
