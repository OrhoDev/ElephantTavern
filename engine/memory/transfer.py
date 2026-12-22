"""Canonical session memory dump/apply for export JSON. Derived indexes stay rebuildable."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.memory.identity import (
    create_entity,
    ensure_memory_event_id,
    get_entity_id_by_name,
)
from engine.memory.schema import _connect, ensure_schema, get_world_time, memory_transaction

logger = logging.getLogger(__name__)

MEMORY_GRAPH_VERSION = 1


def memory_graph_has_turn_events(graph: Any) -> bool:
    """True when a 1.2 payload already carries canonical type=turn rows."""
    if not isinstance(graph, dict):
        return False
    for row in graph.get("events") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("type") or "").strip().lower() == "turn":
            return True
    return False


def dump_session_memory_graph(context: Optional[dict]) -> Dict[str, Any]:
    """Serialize session-scoped events, current attrs/relations, and checkpoints."""
    empty = {
        "version": MEMORY_GRAPH_VERSION,
        "events": [],
        "attributes": [],
        "relations": [],
        "checkpoints": [],
    }
    if not isinstance(context, dict):
        return empty
    ensure_schema()
    sid = ensure_memory_event_id(context)
    conn = _connect()
    try:
        events = [_dump_event_row(r) for r in conn.execute(
            """
            SELECT turn_number, world_clock, type, content, extractions_json,
                   injected_state_json, is_milestone, witnesses_json, memory_tier, created_at
            FROM events
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (sid,),
        ).fetchall()]
        attributes = [_dump_attr_row(r) for r in conn.execute(
            """
            SELECT a.key, a.value, a.value_type, a.confidence, a.source, a.turn_number,
                   e.name AS entity_name, e.type AS entity_type, e.world_id AS entity_world
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ? AND a.superseded_by IS NULL
            ORDER BY a.id ASC
            """,
            (sid,),
        ).fetchall()]
        relations = [_dump_rel_row(r) for r in conn.execute(
            """
            SELECT r.predicate, r.strength, r.valence, r.memo, r.source, r.visibility, r.source_turn,
                   s.name AS subject_name, s.type AS subject_type, s.world_id AS subject_world,
                   o.name AS object_name, o.type AS object_type, o.world_id AS object_world
            FROM relations r
            JOIN entities s ON s.id = r.subject_id
            JOIN entities o ON o.id = r.object_id
            WHERE r.session_id = ? AND r.superseded_by IS NULL
            ORDER BY r.id ASC
            """,
            (sid,),
        ).fetchall()]
        checkpoints = [_dump_checkpoint_row(r) for r in conn.execute(
            """
            SELECT turn_number, schema_version, state_json, created_at
            FROM checkpoints
            WHERE session_id = ?
            ORDER BY turn_number ASC
            """,
            (sid,),
        ).fetchall()]
    finally:
        conn.close()
    return {
        "version": MEMORY_GRAPH_VERSION,
        "events": events,
        "attributes": attributes,
        "relations": relations,
        "checkpoints": checkpoints,
    }


def clear_session_memory_on_conn(conn: sqlite3.Connection, session_id: int) -> None:
    """Drop one memory session's canonical rows on ``conn`` without committing."""
    from engine.memory.events import _delete_event_vec_rows

    sid = int(session_id)
    event_ids = [
        int(row["id"])
        for row in conn.execute("SELECT id FROM events WHERE session_id = ?", (sid,)).fetchall()
    ]
    _delete_event_vec_rows(conn, event_ids)
    if event_ids:
        params = [(eid,) for eid in event_ids]
        conn.executemany("DELETE FROM events_fts WHERE rowid = ?", params)
        try:
            from engine.memory.mentions import delete_mentions_for_events

            delete_mentions_for_events(conn, event_ids)
        except Exception:
            pass
        conn.execute("SAVEPOINT import_drop_embeddings")
        try:
            conn.executemany("DELETE FROM event_embeddings WHERE event_id = ?", params)
            conn.execute("RELEASE SAVEPOINT import_drop_embeddings")
        except Exception as exc:
            conn.execute("ROLLBACK TO SAVEPOINT import_drop_embeddings")
            conn.execute("RELEASE SAVEPOINT import_drop_embeddings")
            logger.warning("Could not drop embeddings for deleted session %s: %s", sid, exc)
        conn.executemany("UPDATE agendas SET triggered_by = NULL WHERE triggered_by = ?", params)
    conn.execute("DELETE FROM events WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM attributes WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM relations WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM checkpoints WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM session_memory_stats WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM agenda_session_state WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM analyst_archive_items WHERE session_id = ?", (sid,))
    conn.execute(
        """
        DELETE FROM analyst_archive_decisions
        WHERE decided_on_session = ? OR source_session_id = ?
        """,
        (sid, sid),
    )


def apply_session_memory_graph(
    context: dict,
    graph: Any,
    conn: Optional[sqlite3.Connection] = None,
) -> int:
    """Write a dumped graph onto this context's memory session id. Returns event count.

    Rows share one transaction. Pass ``conn`` to join the caller's outcome;
    otherwise the whole graph commits or rolls back together.
    """
    if not isinstance(context, dict) or not isinstance(graph, dict):
        return 0
    if conn is None:
        ensure_schema()
        with memory_transaction() as db:
            return _apply_graph_rows(context, graph, db)
    return _apply_graph_rows(context, graph, conn)


def _apply_graph_rows(context: dict, graph: dict, conn: sqlite3.Connection) -> int:
    sid = ensure_memory_event_id(context)
    fallback_world = _fallback_world_id(context)
    written = 0
    for row in graph.get("events") or []:
        if not isinstance(row, dict):
            continue
        _insert_imported_event(sid, row, conn)
        written += 1
    for row in graph.get("attributes") or []:
        if not isinstance(row, dict):
            continue
        _apply_attribute(sid, row, fallback_world, conn)
    for row in graph.get("relations") or []:
        if not isinstance(row, dict):
            continue
        _apply_relation(sid, row, fallback_world, conn)
    for row in graph.get("checkpoints") or []:
        if not isinstance(row, dict):
            continue
        _insert_checkpoint(sid, row, conn)
    try:
        from engine.memory.mentions import rebuild_session_mentions

        rebuild_session_mentions(sid, context, conn=conn)
    except Exception:
        logger.debug("import mention rebuild skipped for session %s", sid, exc_info=True)
    return written


def _fallback_world_id(context: dict) -> str:
    for key in ("sandbox_world_id", "world", "world_id", "target_world_id"):
        val = str(context.get(key) or "").strip()
        if val and not val.startswith("<") and val.lower() != "unknown":
            return val
    return "standalone"


def _dump_event_row(row: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "turn_number": int(row["turn_number"] or 0),
        "world_clock": row["world_clock"],
        "type": str(row["type"] or "turn"),
        "content": str(row["content"] or ""),
        "is_milestone": bool(row["is_milestone"]),
        "memory_tier": str(row["memory_tier"] or "") or None,
        "created_at": row["created_at"],
        "extractions": _loads_json(row["extractions_json"]),
        "injected_state": _loads_json(row["injected_state_json"]),
    }
    if row["witnesses_json"] is None:
        out["witnesses"] = None
    else:
        parsed = _loads_json(row["witnesses_json"])
        out["witnesses"] = parsed if isinstance(parsed, list) else []
    return out


def _dump_attr_row(row: Any) -> Dict[str, Any]:
    return {
        "key": str(row["key"] or ""),
        "value": str(row["value"] or ""),
        "value_type": str(row["value_type"] or "text"),
        "confidence": float(row["confidence"] or 1.0),
        "source": str(row["source"] or "import"),
        "turn_number": row["turn_number"],
        "entity": {
            "name": str(row["entity_name"] or "").strip(),
            "type": str(row["entity_type"] or "character"),
            "world_id": str(row["entity_world"] or "").strip(),
        },
    }


def _dump_rel_row(row: Any) -> Dict[str, Any]:
    return {
        "predicate": str(row["predicate"] or ""),
        "strength": float(row["strength"] or 0.5),
        "valence": str(row["valence"] or "neutral"),
        "memo": row["memo"],
        "visibility": str(row["visibility"] or "public"),
        "source_turn": row["source_turn"],
        "source": str(row["source"] or "import"),
        "subject": {
            "name": str(row["subject_name"] or "").strip(),
            "type": str(row["subject_type"] or "character"),
            "world_id": str(row["subject_world"] or "").strip(),
        },
        "object": {
            "name": str(row["object_name"] or "").strip(),
            "type": str(row["object_type"] or "character"),
            "world_id": str(row["object_world"] or "").strip(),
        },
    }


def _dump_checkpoint_row(row: Any) -> Dict[str, Any]:
    return {
        "turn_number": int(row["turn_number"] or 0),
        "schema_version": int(row["schema_version"] or 1),
        "state": _loads_json(row["state_json"]) if row["state_json"] else {},
        "created_at": row["created_at"],
    }


def _loads_json(raw: Any) -> Any:
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return None


def _insert_imported_event(
    session_id: int,
    row: Dict[str, Any],
    conn: sqlite3.Connection,
) -> None:
    from engine.witness_utils import normalize_witness_names

    event_type = str(row.get("type") or "turn").strip() or "turn"
    try:
        turn_number = int(row.get("turn_number") or 0)
    except (TypeError, ValueError):
        turn_number = 0
    content = str(row.get("content") or "")
    is_milestone = bool(row.get("is_milestone") or event_type == "milestone")
    extractions = row.get("extractions")
    injected = row.get("injected_state")
    try:
        world_clock = int(row["world_clock"]) if row.get("world_clock") is not None else None
    except (TypeError, ValueError):
        world_clock = None
    try:
        created_at = int(row["created_at"]) if row.get("created_at") is not None else None
    except (TypeError, ValueError):
        created_at = None
    memory_tier = str(row.get("memory_tier") or "").strip() or None
    if "witnesses" not in row or row.get("witnesses") is None:
        witnesses_json = None
    else:
        names = row.get("witnesses")
        witnesses_json = json.dumps(normalize_witness_names(names if isinstance(names, list) else []))
    ticks, _ = get_world_time(conn=conn)
    now = int(datetime.now().timestamp())
    conn.execute(
        """INSERT INTO events
           (session_id, turn_number, world_clock, type, content, extractions_json,
            injected_state_json, is_milestone, witnesses_json, memory_tier, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            session_id,
            turn_number,
            world_clock if world_clock is not None else ticks,
            event_type,
            content,
            json.dumps(extractions) if isinstance(extractions, (dict, list)) else None,
            json.dumps(injected) if isinstance(injected, (dict, list)) else None,
            int(is_milestone),
            witnesses_json,
            memory_tier or ("core" if is_milestone else "episodic"),
            created_at if created_at is not None else now,
        ),
    )
    if content:
        conn.execute(
            "INSERT INTO events_fts(rowid, content) VALUES (last_insert_rowid(), ?)",
            (content,),
        )


def _resolve_entity(ref: Any, fallback_world: str, conn: sqlite3.Connection) -> Optional[int]:
    if not isinstance(ref, dict):
        return None
    name = str(ref.get("name") or "").strip()
    if not name:
        return None
    world_id = str(ref.get("world_id") or "").strip() or fallback_world or "standalone"
    entity_type = str(ref.get("type") or "character").strip() or "character"
    existing = get_entity_id_by_name(name, world_id=world_id, conn=conn)
    if existing:
        return int(existing)
    return int(create_entity(name, entity_type, world_id=world_id, conn=conn))


def _apply_attribute(
    session_id: int,
    row: Dict[str, Any],
    fallback_world: str,
    conn: sqlite3.Connection,
) -> None:
    from engine.memory.attributes import _find_attribute_supersede_target
    from engine.memory.identity import coerce_scoped_session_id

    key = str(row.get("key") or "").strip()
    if not key:
        return
    eid = _resolve_entity(row.get("entity"), fallback_world, conn)
    if not eid:
        return
    turn = row.get("turn_number")
    try:
        turn_number = int(turn) if turn is not None else None
    except (TypeError, ValueError):
        turn_number = None
    scoped = coerce_scoped_session_id(session_id)
    old_attr = _find_attribute_supersede_target(conn, eid, key, scoped)
    cur = conn.execute(
        """
        INSERT INTO attributes (
            entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            eid,
            key,
            str(row.get("value")),
            str(row.get("value_type") or "text"),
            float(row.get("confidence") or 1.0),
            str(row.get("source") or "import"),
            scoped,
            turn_number,
            int(datetime.now().timestamp()),
        ),
    )
    if old_attr:
        conn.execute(
            "UPDATE attributes SET superseded_by = ? WHERE id = ?",
            (cur.lastrowid, old_attr["id"]),
        )


def _apply_relation(
    session_id: int,
    row: Dict[str, Any],
    fallback_world: str,
    conn: sqlite3.Connection,
) -> None:
    from engine.memory.attributes import (
        _coerce_source_turn,
        _find_relation_supersede_target,
        _kept_relation_fields,
    )
    from engine.memory.identity import coerce_scoped_session_id
    from engine.relation_visibility import normalize_visibility

    predicate = str(row.get("predicate") or "").strip()
    if not predicate:
        return
    subject = _resolve_entity(row.get("subject"), fallback_world, conn)
    obj = _resolve_entity(row.get("object"), fallback_world, conn)
    if not subject or not obj:
        return
    scoped = coerce_scoped_session_id(session_id)
    old_rel = _find_relation_supersede_target(conn, subject, predicate, obj, scoped)
    prev_visibility, prev_turn = _kept_relation_fields(conn, old_rel)
    visibility = row.get("visibility")
    stored = visibility if visibility is not None else prev_visibility
    stored = normalize_visibility(stored)
    turn = _coerce_source_turn(row.get("source_turn"))
    if turn is None:
        turn = _coerce_source_turn(prev_turn)
    memo = row.get("memo")
    cur = conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, memo, source,
            session_id, created_at, visibility, source_turn
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            subject,
            predicate,
            obj,
            float(row.get("strength") or 0.5),
            str(row.get("valence") or "neutral"),
            str(memo) if memo is not None else None,
            str(row.get("source") or "import"),
            scoped,
            int(datetime.now().timestamp()),
            stored,
            turn,
        ),
    )
    if old_rel:
        conn.execute(
            "UPDATE relations SET superseded_by = ? WHERE id = ?",
            (cur.lastrowid, old_rel["id"]),
        )


def _insert_checkpoint(
    session_id: int,
    row: Dict[str, Any],
    conn: sqlite3.Connection,
) -> None:
    try:
        turn_no = int(row.get("turn_number") or 0)
    except (TypeError, ValueError):
        return
    state = row.get("state")
    if not isinstance(state, dict):
        state = {}
    try:
        schema_version = int(row.get("schema_version") or 1)
    except (TypeError, ValueError):
        schema_version = 1
    try:
        created_at = int(row["created_at"]) if row.get("created_at") is not None else int(datetime.now().timestamp())
    except (TypeError, ValueError):
        created_at = int(datetime.now().timestamp())
    conn.execute(
        """
        INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(session_id, turn_number) DO UPDATE SET
            schema_version = excluded.schema_version,
            state_json = excluded.state_json,
            created_at = excluded.created_at
        """,
        (session_id, turn_no, schema_version, json.dumps(state, default=str), created_at),
    )
