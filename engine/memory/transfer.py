"""Canonical session memory dump/apply for export JSON. Derived indexes stay rebuildable."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from typing import Any, Dict, Optional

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
    """Serialize everything one chat remembers, with what the player corrected in it."""
    if not isinstance(context, dict):
        return {
            "version": MEMORY_GRAPH_VERSION,
            "events": [],
            "attributes": [],
            "relations": [],
            "checkpoints": [],
            "notes": [],
            "goals": [],
            "set_aside": [],
        }
    ensure_schema()
    sid = int(ensure_memory_event_id(context))
    return {**dump_memory_rows(sid), **_dump_turn_extras(sid)}


def dump_memory_rows(sid: int) -> Dict[str, Any]:
    """Every canonical row of one memory session, replaced facts included.

    ``ref`` is the row's id here. ``superseded_by`` names another row's ``ref``.
    Without the replaced rows, the copy could not rewind to before the change.
    """
    conn = _connect()
    try:
        events = [_dump_event_row(r) for r in conn.execute(
            """
            SELECT id, turn_number, world_clock, type, content, extractions_json,
                   injected_state_json, is_milestone, witnesses_json, memory_tier, created_at
            FROM events
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (sid,),
        ).fetchall()]
        attributes = [_dump_attr_row(r) for r in conn.execute(
            """
            SELECT a.id, a.superseded_by, a.created_at,
                   a.key, a.value, a.value_type, a.confidence, a.source, a.turn_number,
                   e.name AS entity_name, e.type AS entity_type, e.world_id AS entity_world
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ?
            ORDER BY a.id ASC
            """,
            (sid,),
        ).fetchall()]
        relations = [_dump_rel_row(r) for r in conn.execute(
            """
            SELECT r.id, r.superseded_by, r.created_at,
                   r.predicate, r.strength, r.valence, r.memo, r.source, r.visibility, r.source_turn,
                   s.name AS subject_name, s.type AS subject_type, s.world_id AS subject_world,
                   o.name AS object_name, o.type AS object_type, o.world_id AS object_world
            FROM relations r
            JOIN entities s ON s.id = r.subject_id
            JOIN entities o ON o.id = r.object_id
            WHERE r.session_id = ?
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


def _dump_turn_extras(sid: int) -> Dict[str, Any]:
    """Notes with the player's corrections, reached goals, and facts set aside for the player.

    ``copy_session_memory`` copies these tables directly, so they are not part of
    ``dump_memory_rows``. Vectors stay out: they are rebuilt when the story is opened.
    """
    from engine.memory.note_fixes import HIDDEN

    conn = _connect()
    try:
        notes = [
            {
                "event": int(r["event_id"]),
                "text": "" if r["model"] == HIDDEN else str(r["content"] or ""),
                "about": r["about"],
                "edited": bool(r["edited"]),
                "hides_scene": r["model"] == HIDDEN,
            }
            for r in conn.execute(
                """
                SELECT n.event_id, n.content, n.model, n.about, n.edited
                FROM event_notes n JOIN events e ON e.id = n.event_id
                WHERE e.session_id = ? ORDER BY n.id ASC
                """,
                (sid,),
            )
        ]
        goals = [
            {"entity": r["name"], "world_id": r["world_id"], "key": r["agenda_key"],
             "status": r["status"], "turn": r["resolved_turn"], "resolved_at": r["resolved_at"]}
            for r in conn.execute(
                """
                SELECT e.name, e.world_id, a.agenda_key, s.status, s.resolved_turn, s.resolved_at
                FROM agenda_session_state s
                JOIN agendas a ON a.id = s.agenda_id JOIN entities e ON e.id = a.entity_id
                WHERE s.session_id = ? AND s.status != 'active' AND trim(COALESCE(a.agenda_key, '')) != ''
                ORDER BY s.id ASC
                """,
                (sid,),
            )
        ]
        set_aside = [
            {"turn": int(r["source_turn"]), "ordinal": int(r["ordinal"]), "payload": _loads_json(r["payload_json"]),
             "created_at": r["created_at"], "status": r["status"], "decided_turn": r["decided_turn"]}
            for r in conn.execute(
                """
                SELECT i.source_turn, i.ordinal, i.payload_json, i.created_at, d.status, d.decided_turn
                FROM analyst_archive_items i
                LEFT JOIN analyst_archive_decisions d ON d.decided_on_session = i.session_id
                 AND d.source_session_id = i.session_id AND d.source_turn = i.source_turn AND d.ordinal = i.ordinal
                WHERE i.session_id = ? ORDER BY i.source_turn ASC, i.ordinal ASC
                """,
                (sid,),
            )
        ]
    finally:
        conn.close()
    return {"notes": notes, "goals": goals, "set_aside": set_aside}


def _dict_rows(graph: dict, name: str) -> list:
    rows = graph.get(name)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _write_turn_extras(sid: int, graph: dict, event_ids: Dict[int, int], conn: sqlite3.Connection) -> None:
    from engine.memory.note_fixes import HIDDEN, MAX_CHARS

    now = int(datetime.now().timestamp())
    for row in _dict_rows(graph, "notes"):
        event_id = event_ids.get(_row_ref(row.get("event")) or 0)
        if not event_id:
            continue
        hides, about = bool(row.get("hides_scene")), row.get("about")
        conn.execute(
            "INSERT INTO event_notes (event_id, content, embedding, model, about, edited) VALUES (?, ?, X'', ?, ?, ?)",
            (
                event_id,
                "" if hides else str(row.get("text") or "")[:MAX_CHARS],
                HIDDEN if hides else "",
                None if about is None else str(about)[:MAX_CHARS],
                int(bool(row.get("edited"))),
            ),
        )
    for row in _dict_rows(graph, "goals"):
        # The goal itself is part of the world. Only what this story did with it travels.
        conn.execute(
            """
            UPDATE agenda_session_state SET status = ?, resolved_turn = ?, resolved_at = ?
            WHERE session_id = ? AND agenda_id IN (
                SELECT a.id FROM agendas a JOIN entities e ON e.id = a.entity_id
                WHERE e.name = ? COLLATE NOCASE AND e.world_id = ? AND a.agenda_key = ?
            )
            """,
            (
                str(row.get("status") or "done"),
                _row_ref(row.get("turn")),
                _row_ref(row.get("resolved_at")),
                sid,
                str(row.get("entity") or ""),
                str(row.get("world_id") or ""),
                str(row.get("key") or ""),
            ),
        )
    for row in _dict_rows(graph, "set_aside"):
        turn, ordinal, payload = _row_ref(row.get("turn")), _row_ref(row.get("ordinal")), row.get("payload")
        if turn is None or ordinal is None or not isinstance(payload, dict):
            continue
        conn.execute(
            """
            INSERT OR IGNORE INTO analyst_archive_items (session_id, source_turn, ordinal, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (sid, turn, ordinal, json.dumps(payload), _row_ref(row.get("created_at")) or now),
        )
        if row.get("status"):
            conn.execute(
                """
                INSERT OR IGNORE INTO analyst_archive_decisions
                    (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sid, sid, turn, ordinal, str(row["status"]), _row_ref(row.get("decided_turn")) or turn),
            )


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
    sid = int(ensure_memory_event_id(context))
    _write_turn_extras(sid, graph, write_memory_rows(sid, graph, context, conn), conn)
    return sum(1 for row in graph.get("events") or [] if isinstance(row, dict))


def write_memory_rows(
    sid: int, graph: dict, context: dict, conn: sqlite3.Connection
) -> Dict[int, int]:
    """Insert dumped rows under ``sid``. Returns dumped event ref -> new event id."""
    fallback_world = _fallback_world_id(context)
    event_ids: Dict[int, int] = {}
    for row in graph.get("events") or []:
        if not isinstance(row, dict):
            continue
        new_id = _insert_imported_event(sid, row, conn)
        ref = _row_ref(row.get("ref"))
        if ref is not None:
            event_ids[ref] = new_id
    for table, write in (("attributes", _apply_attribute), ("relations", _apply_relation)):
        rows = [row for row in graph.get(table) or [] if isinstance(row, dict)]
        new_ids: Dict[int, int] = {}
        for row in rows:
            new_id = write(sid, row, fallback_world, conn)
            ref = _row_ref(row.get("ref"))
            if new_id and ref is not None:
                new_ids[ref] = new_id
        for row in rows:
            new_id = new_ids.get(_row_ref(row.get("ref")) or 0)
            by = _row_ref(row.get("superseded_by"))
            if new_id and by is not None:
                # A replacement that is not in the dump still leaves the row replaced.
                conn.execute(
                    f"UPDATE {table} SET superseded_by = ? WHERE id = ?",
                    (new_ids.get(by, new_id), new_id),
                )
    for row in graph.get("checkpoints") or []:
        if not isinstance(row, dict):
            continue
        _insert_checkpoint(sid, row, conn)
    try:
        from engine.memory.mentions import rebuild_session_mentions

        rebuild_session_mentions(sid, context, conn=conn)
    except Exception:
        logger.debug("import mention rebuild skipped for session %s", sid, exc_info=True)
    return event_ids


def _row_ref(raw: Any) -> Optional[int]:
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _number(raw: Any, default: float) -> float:
    """0.0 is a value: a promise is a bond of strength zero."""
    try:
        return float(raw) if raw is not None else default
    except (TypeError, ValueError):
        return default


def _fallback_world_id(context: dict) -> str:
    for key in ("sandbox_world_id", "world", "world_id", "target_world_id"):
        val = str(context.get(key) or "").strip()
        if val and not val.startswith("<") and val.lower() != "unknown":
            return val
    return "standalone"


def _dump_event_row(row: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "ref": int(row["id"]),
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
        "ref": int(row["id"]),
        "superseded_by": row["superseded_by"],
        "created_at": row["created_at"],
        "key": str(row["key"] or ""),
        "value": str(row["value"] or ""),
        "value_type": str(row["value_type"] or "text"),
        "confidence": _number(row["confidence"], 1.0),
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
        "ref": int(row["id"]),
        "superseded_by": row["superseded_by"],
        "created_at": row["created_at"],
        "predicate": str(row["predicate"] or ""),
        "strength": _number(row["strength"], 0.5),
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
) -> int:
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
    cur = conn.execute(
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
    event_id = int(cur.lastrowid)
    if content:
        conn.execute("INSERT INTO events_fts(rowid, content) VALUES (?, ?)", (event_id, content))
    return event_id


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
) -> Optional[int]:
    from engine.memory.attributes import _find_attribute_supersede_target
    from engine.memory.identity import coerce_scoped_session_id

    key = str(row.get("key") or "").strip()
    if not key:
        return None
    eid = _resolve_entity(row.get("entity"), fallback_world, conn)
    if not eid:
        return None
    turn = row.get("turn_number")
    try:
        turn_number = int(turn) if turn is not None else None
    except (TypeError, ValueError):
        turn_number = None
    scoped = coerce_scoped_session_id(session_id)
    # A row with a ref brings its own replaced-by link. Older exports do not.
    linked = _row_ref(row.get("ref")) is not None
    old_attr = None if linked else _find_attribute_supersede_target(conn, eid, key, scoped)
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
            _number(row.get("confidence"), 1.0),
            str(row.get("source") or "import"),
            scoped,
            turn_number,
            _row_ref(row.get("created_at")) or int(datetime.now().timestamp()),
        ),
    )
    if old_attr:
        conn.execute(
            "UPDATE attributes SET superseded_by = ? WHERE id = ?",
            (cur.lastrowid, old_attr["id"]),
        )
    return int(cur.lastrowid)


def _apply_relation(
    session_id: int,
    row: Dict[str, Any],
    fallback_world: str,
    conn: sqlite3.Connection,
) -> Optional[int]:
    from engine.memory.attributes import (
        _coerce_source_turn,
        _find_relation_supersede_target,
        _kept_relation_fields,
    )
    from engine.memory.identity import coerce_scoped_session_id
    from engine.relation_visibility import normalize_visibility

    predicate = str(row.get("predicate") or "").strip()
    if not predicate:
        return None
    subject = _resolve_entity(row.get("subject"), fallback_world, conn)
    obj = _resolve_entity(row.get("object"), fallback_world, conn)
    if not subject or not obj:
        return None
    scoped = coerce_scoped_session_id(session_id)
    linked = _row_ref(row.get("ref")) is not None
    old_rel = None if linked else _find_relation_supersede_target(conn, subject, predicate, obj, scoped)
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
            _number(row.get("strength"), 0.5),
            str(row.get("valence") or "neutral"),
            str(memo) if memo is not None else None,
            str(row.get("source") or "import"),
            scoped,
            _row_ref(row.get("created_at")) or int(datetime.now().timestamp()),
            stored,
            turn,
        ),
    )
    if old_rel:
        conn.execute(
            "UPDATE relations SET superseded_by = ? WHERE id = ?",
            (cur.lastrowid, old_rel["id"]),
        )
    return int(cur.lastrowid)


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
