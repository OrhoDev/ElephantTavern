"""Canonical session memory dump/apply for export JSON. Derived indexes stay rebuildable."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.memory.identity import (
    create_entity,
    ensure_memory_event_id,
    get_entity_id_by_name,
)
from engine.memory.schema import _connect, ensure_schema, get_world_time, owned_write_conn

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


def apply_session_memory_graph(context: dict, graph: Any) -> int:
    """Write a dumped graph onto this context's memory session id. Returns event count."""
    if not isinstance(context, dict) or not isinstance(graph, dict):
        return 0
    ensure_schema()
    sid = ensure_memory_event_id(context)
    fallback_world = _fallback_world_id(context)
    written = 0
    for row in graph.get("events") or []:
        if not isinstance(row, dict):
            continue
        _insert_imported_event(sid, row)
        written += 1
    for row in graph.get("attributes") or []:
        if not isinstance(row, dict):
            continue
        _apply_attribute(sid, row, fallback_world)
    for row in graph.get("relations") or []:
        if not isinstance(row, dict):
            continue
        _apply_relation(sid, row, fallback_world)
    for row in graph.get("checkpoints") or []:
        if not isinstance(row, dict):
            continue
        _insert_checkpoint(sid, row)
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


def _insert_imported_event(session_id: int, row: Dict[str, Any]) -> None:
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
    with owned_write_conn() as db:
        ticks, _ = get_world_time(conn=db)
        now = int(datetime.now().timestamp())
        db.execute(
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
            db.execute(
                "INSERT INTO events_fts(rowid, content) VALUES (last_insert_rowid(), ?)",
                (content,),
            )


def _resolve_entity(ref: Any, fallback_world: str) -> Optional[int]:
    if not isinstance(ref, dict):
        return None
    name = str(ref.get("name") or "").strip()
    if not name:
        return None
    world_id = str(ref.get("world_id") or "").strip() or fallback_world or "standalone"
    entity_type = str(ref.get("type") or "character").strip() or "character"
    existing = get_entity_id_by_name(name, world_id=world_id)
    if existing:
        return int(existing)
    return int(create_entity(name, entity_type, world_id=world_id))


def _apply_attribute(session_id: int, row: Dict[str, Any], fallback_world: str) -> None:
    from engine.memory.attributes import set_attribute

    key = str(row.get("key") or "").strip()
    if not key:
        return
    eid = _resolve_entity(row.get("entity"), fallback_world)
    if not eid:
        return
    turn = row.get("turn_number")
    try:
        turn_number = int(turn) if turn is not None else None
    except (TypeError, ValueError):
        turn_number = None
    set_attribute(
        eid,
        key,
        row.get("value"),
        str(row.get("value_type") or "text"),
        confidence=float(row.get("confidence") or 1.0),
        source=str(row.get("source") or "import"),
        session_id=session_id,
        turn_number=turn_number,
    )


def _apply_relation(session_id: int, row: Dict[str, Any], fallback_world: str) -> None:
    from engine.memory.attributes import set_relation

    predicate = str(row.get("predicate") or "").strip()
    if not predicate:
        return
    subject = _resolve_entity(row.get("subject"), fallback_world)
    obj = _resolve_entity(row.get("object"), fallback_world)
    if not subject or not obj:
        return
    memo = row.get("memo")
    set_relation(
        subject,
        predicate,
        obj,
        strength=float(row.get("strength") or 0.5),
        valence=str(row.get("valence") or "neutral"),
        memo=str(memo) if memo is not None else None,
        source=str(row.get("source") or "import"),
        session_id=session_id,
        visibility=row.get("visibility"),
        source_turn=row.get("source_turn"),
    )


def _insert_checkpoint(session_id: int, row: Dict[str, Any]) -> None:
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
    conn = _connect()
    try:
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
        conn.commit()
    finally:
        conn.close()
