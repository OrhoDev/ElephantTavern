"""Episodic events, FTS, embeddings, and session memory clone/delete."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.memory.identity import (
    _normalize_world_id,
    _stable_event_id_from_string,
    coerce_scoped_session_id,
    create_entity,
    normalize_memory_event_id,
)
from engine.memory.schema import _connect, ensure_schema, get_world_time, memory_transaction, owned_write_conn
from engine.memory.attributes import set_attribute

logger = __import__("logging").getLogger(__name__)

def log_event(
    session_id: int,
    turn_number: int,
    event_type: str,
    content: str,
    extractions: Optional[Dict] = None,
    injected_state: Optional[Dict] = None,
    is_milestone: bool = False,
    witnesses: Optional[List[str]] = None,
    conn: Optional[sqlite3.Connection] = None,
    world_clock: Optional[int] = None,
    context: Optional[Dict] = None,
):
    from engine.witness_utils import normalize_witness_names

    session_id = coerce_scoped_session_id(session_id)
    if session_id is None:
        raise ValueError("log_event requires a scoped integer session_id")
    ensure_schema()
    witness_names = normalize_witness_names(witnesses)
    witnesses_json = json.dumps(witness_names)
    memory_tier = _memory_tier_for_event(
        event_type, is_milestone=bool(is_milestone), extractions=extractions
    )
    if event_type == "turn" and not witness_names:
        logger.warning(
            "log_event turn %s session %s logged with empty witnesses_json; new [] is nobody",
            turn_number,
            session_id,
        )
    with owned_write_conn(conn) as db:
        if world_clock is None:
            ticks, _ = get_world_time(conn=db)
        else:
            ticks = int(world_clock)
        now = int(datetime.now().timestamp())
        cur = db.execute(
            """INSERT INTO events 
               (session_id, turn_number, world_clock, type, content, extractions_json, injected_state_json, is_milestone, witnesses_json, memory_tier, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id, turn_number, ticks, event_type, content,
                json.dumps(extractions) if extractions else None,
                json.dumps(injected_state) if injected_state else None,
                int(is_milestone),
                witnesses_json,
                memory_tier,
                now,
            ),
        )
        event_id = cur.lastrowid

        if content:
            db.execute(
                "INSERT INTO events_fts(rowid, content) VALUES (last_insert_rowid(), ?)",
                (content,)
            )
        if str(event_type or "").strip().lower() == "turn" and content:
            try:
                from engine.memory.mentions import index_event_mentions

                index_event_mentions(
                    db, int(event_id), int(session_id), int(turn_number), content, context
                )
            except Exception:
                logger.debug("event mention index skipped for event %s", event_id, exc_info=True)

        return event_id

def _delete_event_vec_rows(conn: sqlite3.Connection, event_ids: List[int]) -> None:
    """Drop derived sqlite-vec rows; no-op when vec0 is not loaded."""
    ids = [int(eid) for eid in event_ids if eid is not None]
    if not ids:
        return
    placeholders = ",".join("?" * len(ids))
    try:
        conn.execute(f"DELETE FROM event_vec WHERE rowid IN ({placeholders})", ids)
    except Exception:
        pass

def _delete_turn_episodic_rows(conn, session_id: int, turn_number: int) -> None:
    rows = conn.execute(
        "SELECT id FROM events WHERE session_id = ? AND turn_number = ? AND type = 'turn'",
        (session_id, int(turn_number)),
    ).fetchall()
    for row in rows:
        eid = int(row["id"])
        conn.execute("DELETE FROM events_fts WHERE rowid = ?", (eid,))
        try:
            conn.execute("DELETE FROM event_embeddings WHERE event_id = ?", (eid,))
        except Exception:
            pass
        _delete_event_vec_rows(conn, [eid])
        try:
            from engine.memory.mentions import delete_mentions_for_events

            delete_mentions_for_events(conn, [eid])
        except Exception:
            pass
        conn.execute("DELETE FROM events WHERE id = ?", (eid,))


def delete_turn_episodic_event(session_id: int, turn_number: int) -> None:
    """Drop the canonical turn row so a fallback take is not searchable."""
    ensure_schema()
    with memory_transaction() as conn:
        _delete_turn_episodic_rows(conn, session_id, turn_number)


def replace_turn_episodic_event(
    session_id: int,
    turn_number: int,
    content: str,
    *,
    witnesses: Optional[List[str]] = None,
    context: Optional[Dict] = None,
) -> int:
    """Replace canonical turn episodic rows for one turn (commit-on-advance / regen-safe)."""
    ensure_schema()
    with memory_transaction() as conn:
        _delete_turn_episodic_rows(conn, session_id, turn_number)
        return log_event(
            session_id,
            int(turn_number),
            "turn",
            content,
            witnesses=witnesses,
            conn=conn,
            context=context,
        )

def _memory_tier_for_event(
    event_type: str,
    *,
    is_milestone: bool = False,
    extractions: Optional[Dict] = None,
) -> str:
    et = str(event_type or "").strip().lower()
    if is_milestone or et in {"milestone", "lore_invalidate"}:
        return "core"
    if et == "ese_ledger":
        ops = []
        if isinstance(extractions, dict):
            raw_ops = extractions.get("ese_ops")
            if isinstance(raw_ops, list):
                ops = raw_ops
        core_types = {
            "attribute",
            "relation",
            "milestone",
            "combat_state",
            "spawn_entity",
            "despawn_entity",
            "vitals_delta",
            "lore_invalidate",
        }
        if any(str(o.get("type") or "") in core_types for o in ops if isinstance(o, dict)):
            return "core"
        return "episodic"
    if et in {"combat_state", "spawn_entity", "despawn_entity"}:
        return "core"
    return "episodic"

def insert_episodic(session_id: str, content: str, turn_number: int, keywords: str = "", character_id: str = "", embedding_json: Optional[str] = None) -> int:
    sid_raw = (session_id or "").strip()
    if not sid_raw:
        return 0
    if sid_raw.isdigit():
        sid_int = int(sid_raw)
    else:
        sid_int = _stable_event_id_from_string(sid_raw)
    return log_event(sid_int, turn_number, 'action', content)

def count_episodic_for_session(session_id: str) -> int:
    """How many episodic rows exist for this memory session id (maps to `events`)."""
    sid_raw = (session_id or "").strip()
    if not sid_raw:
        return 0
    if sid_raw.isdigit():
        sid_int = int(sid_raw)
    else:
        sid_int = _stable_event_id_from_string(sid_raw)
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ?",
            (sid_int,),
        ).fetchone()
        return int(row["n"] if row is not None else 0)
    finally:
        conn.close()

def backfill_episodic_from_event_log(session_id: str, event_log: Any) -> None:
    """
    Populate episodic/event rows from a restored session `event_log` so retrieval has history
    after loading an older save that predates DB-backed episodic rows.
    """
    sid = (session_id or "").strip()
    if not sid or not isinstance(event_log, list):
        return
    for item in event_log:
        if not isinstance(item, dict):
            continue
        try:
            turn = int(item.get("turn") or 0)
        except (TypeError, ValueError):
            turn = 0
        typ = str(item.get("type") or "event").strip() or "event"
        detail = str(item.get("detail") or item.get("text") or "").strip()
        char = str(item.get("character") or "").strip()
        parts = [p for p in (typ, char, detail) if p]
        content = " — ".join(parts)[:2000].strip()
        if not content:
            continue
        try:
            insert_episodic(sid, content, turn, keywords=typ[:120])
        except Exception:
            continue

def insert_semantic(session_id: str, subject: str, predicate: str, object_val: str, turn_number: int, keywords: str = "", embedding_json: Optional[str] = None, *, world_id: str) -> int:
    """Retired writer. Play does not store ``legacy.*`` attributes from model text."""
    _ = (session_id, subject, predicate, object_val, turn_number, keywords, embedding_json, world_id)
    return 0


def insert_procedural(world_id: str, content: str, keywords: str = "", source: str = "router", session_id: Optional[str] = None, embedding_json: Optional[str] = None) -> int:
    # Procedural knowledge can be stored as a world-entity attribute
    world_id = _normalize_world_id(world_id)
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id FROM entities WHERE world_id = ? AND name = ? AND type = 'concept'",
            (world_id, world_id),
        )
        row = cur.fetchone()
        if row:
            entity_id = row['id']
        else:
            entity_id = create_entity(world_id, 'concept', world_id=world_id)
        
        set_attribute(entity_id, "procedural_rule", content, 'text', source=source, session_id=session_id)
        return 0
    finally:
        conn.close()

def fetch_recent_episodic(session_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, content, turn_number, type as keywords, created_at as timestamp FROM events WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def fetch_active_semantic(session_id: str, max_rows: int = 2000) -> List[Dict[str, Any]]:
    # Map back to triples for old retriever
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            """SELECT e.name as subject, a.key as predicate, a.value as object, a.turn_number, a.confidence as embedding 
               FROM attributes a JOIN entities e ON a.entity_id = e.id 
               WHERE a.session_id = ? AND a.superseded_by IS NULL LIMIT ?""",
            (session_id, max_rows)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def fetch_all_episodic_for_keywords(session_id: str, max_rows: int = 800) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, content, turn_number, type as keywords, NULL as embedding FROM events WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, max_rows)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def fetch_procedural_for_retrieval(world_id: str, session_id: str, max_rows: int = 400) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            """SELECT a.value as content, a.key as keywords, NULL as embedding 
               FROM attributes a JOIN entities e ON a.entity_id = e.id 
               WHERE e.world_id = ? AND e.name = ? AND e.type = 'concept' AND a.key LIKE 'procedural%' AND a.superseded_by IS NULL LIMIT ?""",
            (world_id, world_id, max_rows)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def load_embedding_blob(blob: Any) -> Optional[List[float]]:
    # New engine doesn't currently store binary embeddings directly in sqlite
    return None

def delete_session_memory(session_id: str, context: Optional[dict] = None) -> None:
    ensure_schema()
    sid = normalize_memory_event_id(session_id, context)
    with memory_transaction() as conn:
        event_ids = [
            int(row["id"])
            for row in conn.execute("SELECT id FROM events WHERE session_id = ?", (sid,)).fetchall()
        ]
        _delete_event_vec_rows(conn, event_ids)
        # events_fts is a standalone FTS5 table with no delete trigger, so dropping the
        # events rows alone leaves searchable orphans: deleted turns keep surfacing in
        # BM25 hits and keep skewing the corpus statistics that rank every other hit.
        if event_ids:
            params = [(eid,) for eid in event_ids]
            conn.executemany("DELETE FROM events_fts WHERE rowid = ?", params)
            try:
                conn.executemany("DELETE FROM event_embeddings WHERE event_id = ?", params)
            except Exception as exc:
                logger.warning("Could not drop embeddings for deleted session %s: %s", sid, exc)
            try:
                from engine.memory.mentions import delete_mentions_for_events

                delete_mentions_for_events(conn, event_ids)
            except Exception:
                pass
            conn.executemany("UPDATE agendas SET triggered_by = NULL WHERE triggered_by = ?", params)
        conn.execute("DELETE FROM events WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM attributes WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM relations WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM checkpoints WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM session_memory_stats WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM agenda_session_state WHERE session_id = ?", (sid,))
        # Overflow Keep/dismiss rows are not events. Leaving them lets a later
        # branch apply a decision for a save that no longer exists.
        conn.execute("DELETE FROM analyst_archive_items WHERE session_id = ?", (sid,))
        conn.execute(
            """
            DELETE FROM analyst_archive_decisions
            WHERE decided_on_session = ? OR source_session_id = ?
            """,
            (sid, sid),
        )

def clone_session_memory_upto(
    src_sid: str,
    dst_sid: str,
    max_turn: int,
    *,
    src_context: Optional[dict] = None,
    dst_context: Optional[dict] = None,
) -> None:
    """Copy episodic events through ``max_turn`` into a new branch memory session."""
    src = normalize_memory_event_id(src_sid, src_context)
    dst = normalize_memory_event_id(dst_sid, dst_context)
    if not src or not dst or src == dst:
        return
    max_turn = int(max_turn)
    ensure_schema()
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO events (
                session_id, turn_number, world_clock, type, content,
                extractions_json, injected_state_json, is_milestone, witnesses_json, memory_tier, created_at
            )
            SELECT ?, turn_number, world_clock, type, content,
                   extractions_json, injected_state_json, is_milestone, witnesses_json, memory_tier, created_at
            FROM events
            WHERE session_id = ? AND COALESCE(turn_number, 0) <= ?
            """,
            (dst, src, max_turn),
        )

        # The bulk copy above writes events rows directly, and events_fts has no insert
        # trigger — without this backfill the branch inherits its history for replay but
        # is invisible to BM25, so lexical recall of pre-fork turns silently returns nothing.
        conn.execute(
            """
            INSERT INTO events_fts(rowid, content)
            SELECT e.id, e.content
            FROM events e
            WHERE e.session_id = ?
              AND COALESCE(e.content, '') != ''
              AND e.id NOT IN (SELECT rowid FROM events_fts)
            """,
            (dst,),
        )

        # ── 2. Active attributes at the fork point ────────────────────────────
        # "Active at max_turn" = the most-recent row per (entity_id, key) that
        # was written at or before max_turn and is not superseded by any row
        # that was also written at or before max_turn.
        cur_attrs = conn.execute(
            """
            SELECT a.entity_id, a.key, a.value, a.value_type, a.confidence, a.source
            FROM attributes a
            WHERE a.session_id = ?
              AND COALESCE(a.turn_number, 0) <= ?
              AND NOT EXISTS (
                  SELECT 1 FROM attributes s
                  WHERE s.session_id = a.session_id
                    AND s.entity_id = a.entity_id
                    AND s.key = a.key
                    AND s.id != a.id
                    AND COALESCE(s.turn_number, 0) <= ?
                    AND s.id > a.id
              )
              AND a.value != ''
            """,
            (src, max_turn, max_turn),
        )
        attr_rows = cur_attrs.fetchall()
        ts_now = int(datetime.now().timestamp())
        for ar in attr_rows:
            # Insert fresh row for the branch - no superseded_by chain to carry over
            conn.execute(
                """
                INSERT INTO attributes
                    (entity_id, key, value, value_type, confidence, source,
                     session_id, turn_number, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ar["entity_id"], ar["key"], ar["value"], ar["value_type"],
                    ar["confidence"], ar["source"],
                    dst, max_turn, ts_now,
                ),
            )

        cur_ev = conn.execute(
            "SELECT MAX(created_at) AS ts FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) <= ?",
            (src, max_turn),
        )
        rel_cutoff_row = cur_ev.fetchone()
        rel_cutoff = rel_cutoff_row["ts"] if rel_cutoff_row and rel_cutoff_row["ts"] is not None else None
        if rel_cutoff is not None:
            cur_rels = conn.execute(
                """
                SELECT subject_id, predicate, object_id, strength, valence, memo, source, visibility, source_turn
                FROM relations
                WHERE session_id = ?
                  AND superseded_by IS NULL
                  AND COALESCE(created_at, 0) <= ?
                """,
                (src, rel_cutoff),
            )
        else:
            cur_rels = conn.execute(
                """
                SELECT subject_id, predicate, object_id, strength, valence, memo, source, visibility, source_turn
                FROM relations
                WHERE session_id = ?
                  AND superseded_by IS NULL
                """,
                (src,),
            )
        for rr in cur_rels.fetchall():
            conn.execute(
                """
                INSERT INTO relations
                    (subject_id, predicate, object_id, strength, valence,
                     memo, source, session_id, created_at, visibility, source_turn)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rr["subject_id"], rr["predicate"], rr["object_id"],
                    rr["strength"], rr["valence"], rr["memo"], rr["source"],
                    dst, ts_now, rr["visibility"] or "public", rr["source_turn"],
                ),
            )

        conn.execute(
            """
            INSERT OR IGNORE INTO event_embeddings (event_id, embedding, model, created_at)
            SELECT dst.id, ee.embedding, ee.model, ee.created_at
            FROM events dst
            JOIN events src
              ON src.session_id = ?
             AND dst.session_id = ?
             AND COALESCE(src.turn_number, 0) = COALESCE(dst.turn_number, 0)
             AND src.type = dst.type
             AND src.content = dst.content
            JOIN event_embeddings ee ON ee.event_id = src.id
            """,
            (src, dst),
        )
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO event_vec (rowid, embedding)
                SELECT dst.id, ev.embedding
                FROM events dst
                JOIN events src
                  ON src.session_id = ?
                 AND dst.session_id = ?
                 AND COALESCE(src.turn_number, 0) = COALESCE(dst.turn_number, 0)
                 AND src.type = dst.type
                 AND src.content = dst.content
                JOIN event_vec ev ON ev.rowid = src.id
                """,
                (src, dst),
            )
        except Exception:
            pass

        conn.execute(
            """
            INSERT OR IGNORE INTO agenda_session_state
                (session_id, agenda_id, status, resolved_turn, resolved_at)
            SELECT ?, agenda_id,
                   CASE WHEN COALESCE(resolved_turn, 0) > ? THEN 'active' ELSE status END,
                   CASE WHEN COALESCE(resolved_turn, 0) > ? THEN NULL ELSE resolved_turn END,
                   CASE WHEN COALESCE(resolved_turn, 0) > ? THEN NULL ELSE resolved_at END
            FROM agenda_session_state
            WHERE session_id = ?
            """,
            (dst, max_turn, max_turn, max_turn, src),
        )

        try:
            from engine.memory.mentions import rebuild_session_mentions

            rebuild_session_mentions(dst, dst_context, conn=conn)
        except Exception:
            logger.debug("branch mention rebuild skipped for session %s", dst, exc_info=True)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def rebind_session_memory(old_sid: str, new_sid: str):
    """
    Migrate all attributes and relations from one session ID to another.
    Useful when a temporary session becomes permanent.
    """
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("UPDATE attributes SET session_id = ? WHERE session_id = ?", (new_sid, old_sid))
        conn.execute("UPDATE relations SET session_id = ? WHERE session_id = ?", (new_sid, old_sid))
        conn.commit()
    finally:
        conn.close()

