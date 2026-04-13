"""
Typed append-only memory stores (SQLite, same DB as sessions).

Episodic: sequential events per session.
Semantic: (subject, predicate, object) triples with supersession.
Procedural: session/world-scoped learned rules (extends static world techniques).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "saves" / "sessions.db"

_memory_schema_ok = False


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def ensure_memory_schema(conn: sqlite3.Connection) -> None:
    global _memory_schema_ok
    if _memory_schema_ok:
        return
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS episodic_store (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            character_id TEXT,
            content TEXT NOT NULL,
            keywords TEXT,
            timestamp TEXT NOT NULL,
            turn_number INTEGER NOT NULL,
            embedding BLOB
        );
        CREATE INDEX IF NOT EXISTS idx_episodic_session ON episodic_store(session_id);
        CREATE INDEX IF NOT EXISTS idx_episodic_turn ON episodic_store(session_id, turn_number);

        CREATE TABLE IF NOT EXISTS semantic_store (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            subject TEXT NOT NULL,
            predicate TEXT NOT NULL,
            object TEXT NOT NULL,
            keywords TEXT,
            timestamp TEXT NOT NULL,
            turn_number INTEGER NOT NULL,
            superseded INTEGER NOT NULL DEFAULT 0,
            superseded_at_turn INTEGER,
            embedding BLOB
        );
        CREATE INDEX IF NOT EXISTS idx_semantic_session ON semantic_store(session_id);
        CREATE INDEX IF NOT EXISTS idx_semantic_subj_pred ON semantic_store(session_id, subject, predicate);
        CREATE INDEX IF NOT EXISTS idx_semantic_active ON semantic_store(session_id, superseded);

        CREATE TABLE IF NOT EXISTS procedural_store (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            world_id TEXT NOT NULL,
            session_id TEXT,
            content TEXT NOT NULL,
            keywords TEXT,
            source TEXT,
            created_at TEXT NOT NULL,
            embedding BLOB
        );
        CREATE INDEX IF NOT EXISTS idx_proc_world ON procedural_store(world_id);
        CREATE INDEX IF NOT EXISTS idx_proc_session ON procedural_store(session_id);
        """
    )
    conn.commit()
    _memory_schema_ok = True


def _norm_key(s: str) -> str:
    return " ".join((s or "").lower().split())


def rebind_session_memory(old_session_id: str, new_session_id: str) -> None:
    if not old_session_id or not new_session_id or old_session_id == new_session_id:
        return
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        conn.execute(
            "UPDATE episodic_store SET session_id = ? WHERE session_id = ?",
            (new_session_id, old_session_id),
        )
        conn.execute(
            "UPDATE semantic_store SET session_id = ? WHERE session_id = ?",
            (new_session_id, old_session_id),
        )
        conn.execute(
            "UPDATE procedural_store SET session_id = ? WHERE session_id = ?",
            (new_session_id, old_session_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_session_memory(session_id: str) -> None:
    if not session_id:
        return
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        conn.execute("DELETE FROM episodic_store WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM semantic_store WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM procedural_store WHERE session_id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()


def count_episodic_for_session(session_id: str) -> int:
    if not session_id:
        return 0
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        cur = conn.execute(
            "SELECT COUNT(*) AS c FROM episodic_store WHERE session_id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        return int(row["c"]) if row else 0
    finally:
        conn.close()


def insert_episodic(
    session_id: str,
    content: str,
    turn_number: int,
    keywords: str = "",
    character_id: str = "",
    embedding_json: Optional[str] = None,
) -> int:
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        emb = embedding_json.encode("utf-8") if embedding_json else None
        cur = conn.execute(
            """
            INSERT INTO episodic_store (session_id, character_id, content, keywords, timestamp, turn_number, embedding)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                (character_id or "").strip() or None,
                content,
                keywords or "",
                datetime.now().isoformat(),
                int(turn_number),
                emb,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def insert_semantic(
    session_id: str,
    subject: str,
    predicate: str,
    object_val: str,
    turn_number: int,
    keywords: str = "",
    embedding_json: Optional[str] = None,
) -> int:
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        sj, pj = _norm_key(subject), _norm_key(predicate)
        # Do not supersede rows authored from Studio/Persona bootstrap —
        # runtime extraction must not replace them.
        conn.execute(
            """
            UPDATE semantic_store
            SET superseded = 1, superseded_at_turn = ?
            WHERE session_id = ? AND superseded = 0
              AND lower(trim(subject)) = ? AND lower(trim(predicate)) = ?
              AND (
                  keywords IS NULL
                  OR (
                      instr(keywords, 'source:studio') = 0
                      AND instr(keywords, 'source:persona') = 0
                  )
              )
            """,
            (int(turn_number), session_id, sj, pj),
        )
        emb = embedding_json.encode("utf-8") if embedding_json else None
        cur = conn.execute(
            """
            INSERT INTO semantic_store
            (session_id, subject, predicate, object, keywords, timestamp, turn_number, superseded, embedding)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                session_id,
                subject.strip(),
                predicate.strip(),
                object_val.strip(),
                keywords or "",
                datetime.now().isoformat(),
                int(turn_number),
                emb,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def insert_procedural(
    world_id: str,
    content: str,
    keywords: str = "",
    source: str = "router",
    session_id: Optional[str] = None,
    embedding_json: Optional[str] = None,
) -> int:
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        emb = embedding_json.encode("utf-8") if embedding_json else None
        cur = conn.execute(
            """
            INSERT INTO procedural_store (world_id, session_id, content, keywords, source, created_at, embedding)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                world_id or "unknown",
                session_id,
                content.strip(),
                keywords or "",
                (source or "router")[:120],
                datetime.now().isoformat(),
                emb,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def fetch_recent_episodic(session_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    if not session_id:
        return []
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        cur = conn.execute(
            """
            SELECT id, content, turn_number, keywords, timestamp
            FROM episodic_store
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def fetch_all_episodic_for_keywords(session_id: str, max_rows: int = 2000) -> List[Dict[str, Any]]:
    if not session_id:
        return []
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        cur = conn.execute(
            """
            SELECT id, content, turn_number, keywords, timestamp, embedding
            FROM episodic_store
            WHERE session_id = ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (session_id, max_rows),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def fetch_active_semantic(session_id: str, max_rows: int = 2000) -> List[Dict[str, Any]]:
    if not session_id:
        return []
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        cur = conn.execute(
            """
            SELECT id, subject, predicate, object, keywords, turn_number, embedding
            FROM semantic_store
            WHERE session_id = ? AND superseded = 0
            ORDER BY id ASC
            LIMIT ?
            """,
            (session_id, max_rows),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def fetch_procedural_for_retrieval(
    world_id: str,
    session_id: Optional[str],
    max_rows: int = 500,
) -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        if session_id:
            cur = conn.execute(
                """
                SELECT id, content, keywords, source, session_id, embedding
                FROM procedural_store
                WHERE world_id = ? AND (session_id IS NULL OR session_id = ?)
                ORDER BY id DESC
                LIMIT ?
                """,
                (world_id or "unknown", session_id, max_rows),
            )
        else:
            cur = conn.execute(
                """
                SELECT id, content, keywords, source, session_id, embedding
                FROM procedural_store
                WHERE world_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (world_id or "unknown", max_rows),
            )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def backfill_episodic_from_event_log(session_id: str, event_log: Sequence[Dict[str, Any]]) -> int:
    """One-time migration: event_log rows -> episodic_store. Returns rows inserted."""
    if not session_id or not event_log:
        return 0
    n = 0
    conn = _connect()
    try:
        ensure_memory_schema(conn)
        for ev in event_log:
            detail = (ev.get("detail") or ev.get("type") or "").strip()
            if not detail:
                continue
            turn = int(ev.get("turn") or 0)
            ts = ev.get("timestamp") or datetime.now().isoformat()
            kw = ""
            conn.execute(
                """
                INSERT INTO episodic_store (session_id, character_id, content, keywords, timestamp, turn_number, embedding)
                VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    session_id,
                    ev.get("character"),
                    detail[:8000],
                    kw,
                    ts,
                    turn,
                ),
            )
            n += 1
        conn.commit()
    finally:
        conn.close()
    return n


def load_embedding_blob(blob: Optional[bytes]) -> Optional[List[float]]:
    if not blob:
        return None
    try:
        return json.loads(blob.decode("utf-8"))
    except Exception:
        return None
