"""ESE submodule."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from engine.ese.combat import _write_combat_active_attr

_VERSIONED_TABLES = frozenset({"attributes", "relations"})


def _owned_by_newer_turn(row: Optional[sqlite3.Row], turn_no: int) -> bool:
    """True when the current row was written by a turn after ``turn_no``."""
    if row is None:
        return False
    raw = row["turn_number"]
    if raw is None:
        return False
    try:
        return int(raw) > int(turn_no)
    except (TypeError, ValueError):
        return False


def _add_turn_witness(db: sqlite3.Connection, session_id: Any, turn_no: int, name: str) -> None:
    """Somebody the narration showed without a tag was at this beat and remembers it."""
    from engine.witness_utils import coerce_witnesses_field, normalize_witness_names

    for row in db.execute(
        "SELECT id, witnesses_json FROM events WHERE session_id = ? AND turn_number = ? AND type = 'turn'",
        (session_id, turn_no),
    ).fetchall():
        seen_by = coerce_witnesses_field(row["witnesses_json"])
        if seen_by is None or not name:
            continue
        db.execute(
            "UPDATE events SET witnesses_json = ? WHERE id = ?",
            (json.dumps(normalize_witness_names([*seen_by, name]), ensure_ascii=False), row["id"]),
        )


def _active_attribute_row(
    db: sqlite3.Connection,
    entity_id: int,
    key: str,
    session_id: Optional[int],
) -> Optional[sqlite3.Row]:
    """Current attribute row, matching ``bulk_set_attributes`` scope."""
    from engine.analyst.attributes import is_session_scoped_attribute

    if session_id is not None and is_session_scoped_attribute(key):
        return db.execute(
            """
            SELECT id, turn_number FROM attributes
            WHERE entity_id = ? AND key = ? AND superseded_by IS NULL AND session_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (int(entity_id), key, session_id),
        ).fetchone()
    return db.execute(
        """
        SELECT id, turn_number FROM attributes
        WHERE entity_id = ? AND key = ? AND superseded_by IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (int(entity_id), key),
    ).fetchone()


def _active_relation_row(
    db: sqlite3.Connection,
    subject_id: int,
    predicate: str,
    object_id: int,
    session_id: Optional[int],
) -> Optional[sqlite3.Row]:
    if session_id is not None:
        return db.execute(
            """
            SELECT id, source_turn AS turn_number FROM relations
            WHERE subject_id = ? AND predicate = ? AND object_id = ?
              AND superseded_by IS NULL AND session_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (int(subject_id), predicate, int(object_id), session_id),
        ).fetchone()
    return db.execute(
        """
        SELECT id, source_turn AS turn_number FROM relations
        WHERE subject_id = ? AND predicate = ? AND object_id = ?
          AND superseded_by IS NULL AND session_id IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (int(subject_id), predicate, int(object_id)),
    ).fetchone()


def _note_high_row_id(db: sqlite3.Connection, table: str, row_id: int) -> None:
    row = db.execute(
        "SELECT seq FROM sqlite_sequence WHERE name = ?",
        (table,),
    ).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)",
            (table, int(row_id)),
        )
        return
    if int(row["seq"]) < int(row_id):
        db.execute(
            "UPDATE sqlite_sequence SET seq = ? WHERE name = ?",
            (int(row_id), table),
        )


def _insert_history_behind_active(
    db: sqlite3.Connection,
    table: str,
    active_id: int,
    insert_sql: str,
    insert_params: Sequence[Any],
) -> None:
    """Insert an older turn's row without making it the current value.

    ``bulk_set_attributes`` would mark the active row superseded by this insert.
    Session reads also treat the highest id at or before the live turn as
    current, so the active row keeps ``superseded_by`` null and its id moves
    above the late insert.
    """
    if table not in _VERSIONED_TABLES:
        raise ValueError(table)
    active_id = int(active_id)
    children = [
        int(r["id"])
        for r in db.execute(
            f"SELECT id FROM {table} WHERE superseded_by = ?",
            (active_id,),
        ).fetchall()
    ]
    if children:
        db.execute(
            f"UPDATE {table} SET superseded_by = NULL WHERE superseded_by = ?",
            (active_id,),
        )
    cur = db.execute(insert_sql, tuple(insert_params))
    hist_id = int(cur.lastrowid)
    new_active_id = hist_id + 1
    while db.execute(
        f"SELECT 1 FROM {table} WHERE id = ?",
        (new_active_id,),
    ).fetchone():
        new_active_id += 1
    moved = db.execute(
        f"UPDATE {table} SET id = ? WHERE id = ?",
        (new_active_id, active_id),
    )
    if moved.rowcount == 0:
        raise RuntimeError(f"could not keep active {table} row {active_id}")
    _note_high_row_id(db, table, new_active_id)
    db.execute(
        f"UPDATE {table} SET superseded_by = ? WHERE id = ?",
        (new_active_id, hist_id),
    )
    if children:
        placeholders = ",".join("?" for _ in children)
        db.execute(
            f"UPDATE {table} SET superseded_by = ? WHERE id IN ({placeholders})",
            (new_active_id, *children),
        )


def _store_late_attribute(
    db: sqlite3.Connection,
    spec: Dict[str, Any],
    active_id: int,
) -> None:
    ts = int(datetime.now().timestamp())
    _insert_history_behind_active(
        db,
        "attributes",
        active_id,
        """
        INSERT INTO attributes (
            entity_id, key, value, value_type, confidence, source,
            session_id, turn_number, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            spec["entity_id"],
            spec["key"],
            str(spec["value"]),
            spec["value_type"],
            spec.get("confidence", 1.0),
            spec.get("source", "analyst"),
            spec.get("session_id"),
            spec.get("turn_number"),
            ts,
        ),
    )


def _store_late_relation(
    db: sqlite3.Connection,
    spec: Dict[str, Any],
    active_id: int,
) -> None:
    """Store an older edge as history. The newer edge stays the active row."""
    from engine.relation_visibility import normalize_visibility

    ts = int(datetime.now().timestamp())
    cur = db.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, memo,
            source, session_id, created_at, visibility, source_turn
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            spec["subject_id"],
            spec["predicate"],
            spec["object_id"],
            spec.get("strength", 0.5),
            spec.get("valence", "neutral"),
            spec.get("memo"),
            spec.get("source", "analyst"),
            spec.get("session_id"),
            ts,
            normalize_visibility(spec.get("visibility")),
            spec.get("source_turn"),
        ),
    )
    db.execute(
        "UPDATE relations SET superseded_by = ? WHERE id = ?",
        (int(active_id), int(cur.lastrowid)),
    )


def _pair_has_newer_other_predicate(
    db: sqlite3.Connection,
    subject_id: int,
    object_id: int,
    session_id: Optional[int],
    predicate: str,
    turn_no: int,
) -> bool:
    if session_id is None:
        return False
    rows = db.execute(
        """
        SELECT predicate, source_turn FROM relations
        WHERE subject_id = ? AND object_id = ? AND session_id = ?
          AND superseded_by IS NULL
          AND lower(predicate) NOT IN ('promised', 'holds')
        """,
        (int(subject_id), int(object_id), session_id),
    ).fetchall()
    for row in rows:
        if str(row["predicate"]) == str(predicate):
            continue
        raw = row["source_turn"]
        if raw is None:
            continue
        try:
            if int(raw) > int(turn_no):
                return True
        except (TypeError, ValueError):
            continue
    return False


def _canonical_json(value: Any) -> Optional[str]:
    """Stable identity text for an op payload. Dict key order is not part of it."""
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return None


def _same_stored_number(left: Any, right: Any) -> bool:
    try:
        return abs(float(left) - float(right)) <= 1e-6
    except (TypeError, ValueError):
        return False


def _attribute_identity_key(spec: Dict[str, Any]) -> Tuple[Any, ...]:
    from engine.memory_store import coerce_scoped_session_id

    turn = spec.get("turn_number")
    try:
        turn_key: Optional[int] = None if turn is None else int(turn)
    except (TypeError, ValueError):
        turn_key = None
    try:
        confidence_key: Optional[float] = round(float(spec.get("confidence", 1.0)), 6)
    except (TypeError, ValueError):
        confidence_key = None
    return (
        int(spec["entity_id"]),
        str(spec.get("key") or ""),
        str(spec.get("value")),
        str(spec.get("value_type") or ""),
        str(spec.get("source") or ""),
        coerce_scoped_session_id(spec.get("session_id")),
        turn_key,
        confidence_key,
    )


def _attribute_identity_exists(db: sqlite3.Connection, spec: Dict[str, Any]) -> bool:
    """True when this session and turn already stored this attribute value."""
    from engine.memory_store import coerce_scoped_session_id

    try:
        entity_id = int(spec["entity_id"])
        turn_number = int(spec["turn_number"])
    except (KeyError, TypeError, ValueError):
        return False
    key = str(spec.get("key") or "")
    if not key:
        return False
    sid = coerce_scoped_session_id(spec.get("session_id"))
    params: List[Any] = [
        entity_id,
        key,
        str(spec.get("value")),
        str(spec.get("value_type") or ""),
        str(spec.get("source") or ""),
        turn_number,
    ]
    sql = """
        SELECT confidence FROM attributes
        WHERE entity_id = ? AND key = ? AND value = ? AND value_type = ?
          AND source = ? AND turn_number = ?
    """
    if sid is None:
        sql += " AND session_id IS NULL"
    else:
        sql += " AND session_id = ?"
        params.append(sid)
    want = spec.get("confidence", 1.0)
    for row in db.execute(sql, tuple(params)):
        if _same_stored_number(row["confidence"], want):
            return True
    return False


def _relation_identity_key(spec: Dict[str, Any]) -> Tuple[Any, ...]:
    from engine.memory_store import coerce_scoped_session_id

    turn = spec.get("source_turn")
    try:
        turn_key: Optional[int] = None if turn is None else int(turn)
    except (TypeError, ValueError):
        turn_key = None
    try:
        strength_key: Optional[float] = round(float(spec.get("strength", 0.5)), 6)
    except (TypeError, ValueError):
        strength_key = None
    memo = spec.get("memo")
    raw_vis = spec.get("visibility")
    vis_key = None if raw_vis is None or not str(raw_vis).strip() else str(raw_vis).strip().lower()
    return (
        int(spec["subject_id"]),
        str(spec.get("predicate") or ""),
        int(spec["object_id"]),
        strength_key,
        str(spec.get("valence", "neutral")),
        "" if memo is None else str(memo),
        vis_key,
        str(spec.get("source") or "analyst"),
        coerce_scoped_session_id(spec.get("session_id")),
        turn_key,
    )


def _relation_identity_exists(db: sqlite3.Connection, spec: Dict[str, Any]) -> bool:
    """True when this session and turn already stored this relation edge."""
    from engine.memory_store import coerce_scoped_session_id
    from engine.relation_visibility import normalize_visibility

    try:
        subject_id = int(spec["subject_id"])
        object_id = int(spec["object_id"])
    except (KeyError, TypeError, ValueError):
        return False
    predicate = str(spec.get("predicate") or "")
    if not predicate:
        return False
    sid = coerce_scoped_session_id(spec.get("session_id"))
    turn = spec.get("source_turn")
    params: List[Any] = [
        subject_id,
        predicate,
        object_id,
        str(spec.get("source") or "analyst"),
    ]
    sql = """
        SELECT strength, valence, memo, visibility FROM relations
        WHERE subject_id = ? AND predicate = ? AND object_id = ? AND source = ?
    """
    if turn is None:
        sql += " AND source_turn IS NULL"
    else:
        try:
            turn_number = int(turn)
        except (TypeError, ValueError):
            return False
        sql += " AND source_turn = ?"
        params.append(turn_number)
    if sid is None:
        sql += " AND session_id IS NULL"
    else:
        sql += " AND session_id = ?"
        params.append(sid)
    raw_vis = spec.get("visibility")
    want_vis = None
    if raw_vis is not None and str(raw_vis).strip():
        want_vis = normalize_visibility(raw_vis)
    try:
        want_strength = float(spec.get("strength", 0.5))
    except (TypeError, ValueError):
        return False
    want_valence = str(spec.get("valence", "neutral"))
    memo = spec.get("memo")
    want_memo = "" if memo is None else str(memo)
    for row in db.execute(sql, tuple(params)):
        if not _same_stored_number(row["strength"], want_strength):
            continue
        if str(row["valence"] or "") != want_valence:
            continue
        stored_memo = "" if row["memo"] is None else str(row["memo"])
        if stored_memo != want_memo:
            continue
        if want_vis is not None and normalize_visibility(row["visibility"]) != want_vis:
            continue
        return True
    return False


def _event_identity_exists(
    db: sqlite3.Connection,
    session_id: Any,
    turn_number: int,
    event_type: str,
    content: str,
) -> bool:
    """True when this session and turn already logged this event payload."""
    from engine.memory_store import coerce_scoped_session_id

    sid = coerce_scoped_session_id(session_id)
    if sid is None or not event_type:
        return False
    row = db.execute(
        """
        SELECT 1 FROM events
        WHERE session_id = ? AND turn_number = ? AND type = ? AND content = ?
        LIMIT 1
        """,
        (sid, int(turn_number), event_type, content),
    ).fetchone()
    return row is not None


def _ledger_identity_exists(
    db: sqlite3.Connection,
    session_id: Any,
    turn_number: int,
    applied: Sequence[Dict[str, Any]],
) -> bool:
    """True when an ``ese_ledger`` row already stores this canonical op list."""
    from engine.memory_store import coerce_scoped_session_id

    sid = coerce_scoped_session_id(session_id)
    target = _canonical_json(list(applied))
    if sid is None or target is None:
        return False
    rows = db.execute(
        """
        SELECT extractions_json FROM events
        WHERE session_id = ? AND turn_number = ? AND type = 'ese_ledger'
        """,
        (sid, int(turn_number)),
    ).fetchall()
    for row in rows:
        raw = row["extractions_json"]
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        ops = payload.get("ese_ops")
        if isinstance(ops, list) and _canonical_json(ops) == target:
            return True
    return False


def _retire_older_pair_predicates(
    db: sqlite3.Connection,
    subject_id: int,
    object_id: int,
    session_id: Optional[int],
    predicate: str,
    turn_no: int,
) -> None:
    """Retire older labels on this pair. Edges from a later turn stay active."""
    if session_id is None:
        return
    active = _active_relation_row(db, subject_id, predicate, object_id, session_id)
    if active is None:
        return
    db.execute(
        """
        UPDATE relations
        SET superseded_by = ?
        WHERE subject_id = ? AND object_id = ? AND session_id = ?
          AND superseded_by IS NULL AND id != ?
          AND COALESCE(source_turn, 0) <= ?
          AND lower(predicate) NOT IN ('promised', 'holds')
        """,
        (
            int(active["id"]),
            int(subject_id),
            int(object_id),
            session_id,
            int(active["id"]),
            int(turn_no),
        ),
    )


def _push_character_state(
    db: sqlite3.Connection,
    character: Dict[str, Any],
    *,
    session_id: Any,
    turn_number: int,
    world_id: str,
) -> None:
    """Mirror vitals unless a newer turn already owns that key.

    ``push_state_to_db`` supersedes every key it writes. Keys a later turn
    already wrote are stored as history instead, and the rest still push.
    """
    from engine.memory_store import coerce_scoped_session_id, get_entity_id_by_name, push_state_to_db

    eid = get_entity_id_by_name(character.get("name"), world_id=world_id, conn=db)
    if not eid:
        push_state_to_db(
            character,
            session_id=session_id,
            turn_number=turn_number,
            world_id=world_id,
            conn=db,
        )
        return
    sid = coerce_scoped_session_id(session_id)
    state = character.get("state") if isinstance(character.get("state"), dict) else {}
    stats = state.get("stats") if isinstance(state.get("stats"), dict) else {}
    statuses = state.get("status_effects") if isinstance(state.get("status_effects"), dict) else {}
    conditions = state.get("conditions") if isinstance(state.get("conditions"), list) else []
    stale: List[Tuple[Dict[str, Any], int]] = []
    fresh_stats: Dict[str, Any] = {}
    fresh_statuses: Dict[str, Any] = {}
    fresh_conditions: List[Any] = []
    include_conditions = False
    skipped_existing: List[str] = []

    def _consider(key: str, value: Any, value_type: str) -> bool:
        spec = {
            "entity_id": int(eid),
            "key": key,
            "value": value,
            "value_type": value_type,
            "confidence": 1.0,
            "source": "system",
            "session_id": sid,
            "turn_number": turn_number,
        }
        if _attribute_identity_exists(db, spec):
            skipped_existing.append(key)
            return False
        active = _active_attribute_row(db, int(eid), key, sid)
        if not _owned_by_newer_turn(active, turn_number):
            return True
        stale.append(
            (
                {
                    "entity_id": int(eid),
                    "key": key,
                    "value": value,
                    "value_type": value_type,
                    "confidence": 1.0,
                    "source": "system",
                    "session_id": sid,
                    "turn_number": turn_number,
                },
                int(active["id"]),
            )
        )
        return False

    for sk, sv in stats.items():
        value_type = "int" if isinstance(sv, int) else "float"
        if _consider(f"vitals.{sk}", sv, value_type):
            fresh_stats[sk] = sv
    for sk, sv in statuses.items():
        if _consider(f"status.{sk}", sv, "int"):
            fresh_statuses[sk] = sv
    if conditions:
        if _consider("status.conditions", ",".join(conditions), "text"):
            include_conditions = True
            fresh_conditions = list(conditions)
    for spec, active_id in stale:
        _store_late_attribute(db, spec, active_id)
    if not stale and not skipped_existing:
        push_state_to_db(
            character,
            session_id=session_id,
            turn_number=turn_number,
            world_id=world_id,
            conn=db,
        )
        return
    if not fresh_stats and not fresh_statuses and not include_conditions:
        return
    filtered = dict(character)
    filtered_state = dict(state)
    filtered_state["stats"] = fresh_stats
    filtered_state["status_effects"] = fresh_statuses
    filtered_state["conditions"] = fresh_conditions if include_conditions else []
    filtered["state"] = filtered_state
    push_state_to_db(
        filtered,
        session_id=session_id,
        turn_number=turn_number,
        world_id=world_id,
        conn=db,
    )


def _write_combat_mirror(
    db: sqlite3.Connection,
    context: Dict[str, Any],
    *,
    session_id: Any,
    turn_number: int,
) -> None:
    """Persist ``session.combat_active`` unless a newer turn already wrote it."""
    from engine.ese.work import _resolve_session_entity_id
    from engine.memory_store import coerce_scoped_session_id

    sid = coerce_scoped_session_id(session_id)
    entity_id = _resolve_session_entity_id(context, conn=db, session_id=session_id)
    if not entity_id:
        return
    spec = {
        "entity_id": int(entity_id),
        "key": "session.combat_active",
        "value": bool(context.get("combat_active")),
        "value_type": "bool",
        "confidence": 1.0,
        "source": "ese",
        "session_id": sid,
        "turn_number": turn_number,
    }
    if _attribute_identity_exists(db, spec):
        return
    active = _active_attribute_row(db, int(entity_id), "session.combat_active", sid)
    if _owned_by_newer_turn(active, turn_number):
        _store_late_attribute(db, spec, int(active["id"]))
        return
    _write_combat_active_attr(
        context,
        bool(context.get("combat_active")),
        session_id=session_id,
        turn_number=turn_number,
        conn=db,
    )


def persist_applied_ese_ops(
    ese_out: Dict[str, Any],
    context: Dict[str, Any],
    *,
    session_id: Optional[int],
    turn_number: int,
    replay_mode: bool = False,
    push_character_vitals: bool = False,
    conn: Optional[sqlite3.Connection] = None,
) -> None:
    """Write already-applied RAM ops to SQLite without mutating live combat/roster.

    All SQLite work runs in one ``memory_transaction`` unless ``conn`` is passed
    (already inside a transaction). Persist is write-only: it does not assign
    ``combat_active`` on the context it is given. An older turn's attribute,
    relation, vitals, or combat flag is stored as history and does not replace
    a newer turn's active row. Replay still applies agenda completion and spawn
    vitals, and it does not insert milestone, agenda, spawn, or despawn events again.
    A second persist of the same op for this session and turn does not insert
    another event, attribute, or relation. Identity is the session, the turn, the
    op type, and the ids or canonical fields that row already stores.
    """
    import engine.ese_apply as ese

    bulk_set_attributes = ese.bulk_set_attributes
    bulk_set_relations = ese.bulk_set_relations
    _raw_log_event = ese.log_event
    memory_transaction = ese.memory_transaction

    def log_event(*args, **kwargs):
        if isinstance(context.get("chrono"), dict) and "world_clock" not in kwargs:
            from engine.memory_store import chrono_absolute_minutes

            kwargs["world_clock"] = chrono_absolute_minutes(context)
        kwargs.setdefault("context", context)
        return _raw_log_event(*args, **kwargs)
    world_id_from_context = ese.world_id_from_context

    from engine.context import get_active_character
    from engine.memory_store import coerce_scoped_session_id

    if not session_id:
        return
    applied = [op for op in (ese_out.get("applied_ops") or []) if isinstance(op, dict)]
    chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    archive_present = isinstance(ese_out, dict) and "archive_overflow" in ese_out
    if not applied and not (push_character_vitals and chars) and not archive_present:
        return
    turn_no = int(turn_number or context.get("turn_count") or 0)
    witnesses = context.get("_turn_witnesses")

    pending_embeds: List[tuple] = []

    def _queue_embed(event_id: Any, content: str) -> None:
        if event_id and str(content or "").strip():
            pending_embeds.append((int(event_id), str(content)))

    scoped_session = coerce_scoped_session_id(session_id)

    def _write(db: sqlite3.Connection) -> None:
        attr_batch: List[Dict[str, Any]] = []
        rel_batch: List[Dict[str, Any]] = []
        deferred_pair_retire: List[Tuple[Any, Any, str]] = []
        seen_attr: set = set()
        seen_rel: set = set()
        for change in applied:
            op_type = str(change.get("type") or "").strip()
            if op_type == "attribute":
                eid = change.get("_entity_id") or change.get("entity_id")
                attribute = str(change.get("attribute") or change.get("key") or "").strip()
                if not eid or not attribute:
                    continue
                new_val = change.get("new_value")
                val_type = "str"
                if isinstance(new_val, bool):
                    val_type = "bool"
                elif isinstance(new_val, int):
                    val_type = "int"
                elif isinstance(new_val, float):
                    val_type = "float"
                elif isinstance(new_val, (dict, list)):
                    val_type = "json"
                    new_val = json.dumps(new_val)
                spec = {
                    "entity_id": eid,
                    "key": attribute,
                    "value": new_val,
                    "value_type": val_type,
                    "confidence": float(change.get("confidence") or 1.0),
                    "source": "analyst",
                    "session_id": session_id,
                    "turn_number": turn_no,
                }
                attr_key = _attribute_identity_key(spec)
                if attr_key in seen_attr or _attribute_identity_exists(db, spec):
                    continue
                seen_attr.add(attr_key)
                active = _active_attribute_row(db, int(eid), attribute, scoped_session)
                if _owned_by_newer_turn(active, turn_no):
                    late = dict(spec)
                    late["session_id"] = scoped_session
                    _store_late_attribute(db, late, int(active["id"]))
                    continue
                attr_batch.append(spec)
                if attribute == "knowledge.job":
                    from engine.memory.entity_aliases import job_alias_spec

                    alias_spec = job_alias_spec(
                        context,
                        str(change.get("entity") or ""),
                        new_val,
                        entity_id=int(eid),
                        session_id=scoped_session,
                        turn_number=turn_no,
                        source="analyst",
                        conn=db,
                    )
                    if alias_spec:
                        extra_id = _attribute_identity_key(alias_spec)
                        if extra_id not in seen_attr and not _attribute_identity_exists(db, alias_spec):
                            seen_attr.add(extra_id)
                            attr_batch.append(alias_spec)
                if attribute == "material":
                    from engine.story_objects import _label_with_material, alias_attribute_key

                    label_row = db.execute(
                        """
                        SELECT value FROM attributes
                        WHERE entity_id = ? AND session_id = ? AND key = 'label'
                          AND superseded_by IS NULL
                        ORDER BY id DESC LIMIT 1
                        """,
                        (int(eid), scoped_session),
                    ).fetchone()
                    current_label = str((label_row["value"] if label_row else "") or "").strip()
                    next_label = _label_with_material(
                        current_label, str(new_val or ""),
                    )
                    if (
                        current_label
                        and next_label
                        and next_label.casefold() != current_label.casefold()
                    ):
                        alias_key = alias_attribute_key(current_label)
                        extras = []
                        if alias_key:
                            extras.append((alias_key, current_label))
                        extras.append(("label", next_label))
                        for extra_key, extra_val in extras:
                            extra = dict(spec)
                            extra["key"] = extra_key
                            extra["value"] = extra_val
                            extra_id = _attribute_identity_key(extra)
                            if extra_id in seen_attr or _attribute_identity_exists(db, extra):
                                continue
                            seen_attr.add(extra_id)
                            attr_batch.append(extra)
            elif op_type == "relation":
                subj_id = change.get("_subject_id")
                obj_id = change.get("_object_id")
                predicate = change.get("predicate")
                if not subj_id or not obj_id or not predicate:
                    continue
                rel_spec = {
                    "subject_id": subj_id,
                    "predicate": predicate,
                    "object_id": obj_id,
                    "strength": float(change.get("strength", 0.5)),
                    "valence": change.get("valence", "neutral"),
                    "memo": change.get("memo", ""),
                    "visibility": change.get("visibility"),
                    "source_turn": turn_no,
                    "source": "analyst",
                    "session_id": session_id,
                    "replace_pair": bool(change.get("_replace_pair")),
                }
                rel_key = _relation_identity_key(rel_spec)
                if rel_key in seen_rel or _relation_identity_exists(db, rel_spec):
                    continue
                seen_rel.add(rel_key)
                active_rel = _active_relation_row(
                    db, int(subj_id), str(predicate), int(obj_id), scoped_session
                )
                if _owned_by_newer_turn(active_rel, turn_no):
                    late_rel = dict(rel_spec)
                    late_rel["session_id"] = scoped_session
                    _store_late_relation(db, late_rel, int(active_rel["id"]))
                    continue
                if rel_spec["replace_pair"] and _pair_has_newer_other_predicate(
                    db, int(subj_id), int(obj_id), scoped_session, str(predicate), turn_no
                ):
                    rel_spec["replace_pair"] = False
                    deferred_pair_retire.append((subj_id, obj_id, str(predicate)))
                rel_batch.append(rel_spec)
            elif op_type == "milestone":
                # Replay already stored this event. Inserting it again duplicates the row and its search index.
                if replay_mode:
                    continue
                content = str(change.get("content") or "").strip()
                if content and not _event_identity_exists(
                    db, session_id, turn_no, "milestone", content
                ):
                    event_id = log_event(
                        session_id=session_id,
                        turn_number=turn_no,
                        event_type="milestone",
                        content=content,
                        is_milestone=True,
                        witnesses=witnesses,
                        conn=db,
                    )
                    if event_id:
                        _queue_embed(event_id, content)
            elif op_type == "storyline":
                if not replay_mode:
                    from engine.storylines.scene import write_change

                    write_change(context, int(session_id), turn_no, change, witnesses or [], db)
            elif op_type == "complete_agenda":
                from engine.agenda_manager import complete_session_agenda

                eid = change.get("_entity_id") or change.get("entity_id")
                agenda_key = str(change.get("agenda_key") or "").strip().lower()
                if not eid or not agenda_key:
                    continue
                try:
                    wid = world_id_from_context(context)
                except ValueError:
                    wid = None
                goal = complete_session_agenda(
                    int(session_id),
                    int(eid),
                    agenda_key,
                    turn_no,
                    world_id=wid,
                    conn=db,
                )
                if not goal:
                    continue
                if replay_mode:
                    continue
                content = str(change.get("_milestone_content") or "").strip()
                if not content:
                    who = str(change.get("entity") or "").strip()
                    content = f"{who} completed arc: {goal}" if who else f"agenda:{agenda_key}"
                if content and not _event_identity_exists(
                    db, session_id, turn_no, "milestone", content
                ):
                    event_id = log_event(
                        session_id=session_id,
                        turn_number=turn_no,
                        event_type="milestone",
                        content=content,
                        is_milestone=True,
                        witnesses=witnesses,
                        conn=db,
                    )
                    if event_id:
                        _queue_embed(event_id, content)
            elif op_type == "combat_state":
                evidence = str(change.get("evidence") or "").strip()
                content = f"combat_active={bool(change.get('combat_active'))}" + (
                    f" — {evidence}" if evidence else ""
                )
                if _event_identity_exists(db, session_id, turn_no, "combat_state", content):
                    continue
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="combat_state",
                    content=content,
                    witnesses=witnesses,
                    conn=db,
                )
            elif op_type == "spawn_entity":
                spawned_name = change.get("spawned_name") or change.get("entity_id")
                spawned_char = get_active_character(context, str(spawned_name or ""))
                if spawned_char and not push_character_vitals:
                    _push_character_state(
                        db,
                        spawned_char,
                        session_id=session_id,
                        turn_number=turn_no,
                        world_id=world_id_from_context(context),
                    )
                if replay_mode:
                    continue
                if change.get("source") == "analyst_cast":
                    _add_turn_witness(db, session_id, turn_no, str(spawned_name or ""))
                content = f"Spawned {spawned_name} into scene."
                if _event_identity_exists(db, session_id, turn_no, "spawn_entity", content):
                    continue
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="spawn_entity",
                    content=content,
                    witnesses=witnesses,
                    conn=db,
                )
            elif op_type == "despawn_entity":
                if replay_mode:
                    continue
                content = (
                    f"Removed {change.get('despawned_name') or change.get('entity_id')} from scene."
                )
                if _event_identity_exists(db, session_id, turn_no, "despawn_entity", content):
                    continue
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="despawn_entity",
                    content=content,
                    witnesses=witnesses,
                    conn=db,
                )
        if attr_batch:
            bulk_set_attributes(attr_batch, conn=db)
            try:
                from engine.memory.mentions import backfill_phrase_on_conn
                from engine.story_objects import is_story_object_attribute

                for item in attr_batch:
                    key = str((item or {}).get("key") or "")
                    scoped = coerce_scoped_session_id(session_id)
                    if scoped and (key in {"label", "catalog_id"} or key.startswith("alias.")):
                        backfill_phrase_on_conn(
                            db, int(scoped), str((item or {}).get("value") or "")
                        )
                    elif is_story_object_attribute(key):
                        continue
            except Exception:
                pass
        if rel_batch:
            bulk_set_relations(rel_batch, conn=db)
        for subj_id, obj_id, predicate in deferred_pair_retire:
            _retire_older_pair_predicates(
                db, subj_id, obj_id, scoped_session, predicate, turn_no
            )
        if applied and "combat_active" in context:
            _write_combat_mirror(
                db,
                context,
                session_id=session_id,
                turn_number=turn_no,
            )
        if applied and not replay_mode and not _ledger_identity_exists(
            db, session_id, turn_no, applied
        ):
            log_event(
                session_id=session_id,
                turn_number=turn_no,
                event_type="ese_ledger",
                content=f"Applied {len(applied)} ESE operation(s).",
                extractions={"ese_ops": applied},
                witnesses=witnesses,
                conn=db,
            )
        if push_character_vitals:
            world_id = world_id_from_context(context)
            for char in chars:
                _push_character_state(
                    db,
                    char,
                    session_id=session_id,
                    turn_number=turn_no,
                    world_id=world_id,
                )
        if isinstance(ese_out, dict) and "archive_overflow" in ese_out:
            from engine.memory.archive import write_analyst_archive

            raw_overflow = ese_out.get("archive_overflow") or []
            write_analyst_archive(
                int(session_id),
                turn_no,
                raw_overflow if isinstance(raw_overflow, list) else [],
                conn=db,
            )

    if conn is not None:
        # Caller still holds the write transaction; embedding now would outlive a rollback.
        _write(conn)
        return
    with memory_transaction() as txn:
        _write(txn)
    if pending_embeds:
        from engine.memory.retrieval import _embed_and_store_event
        from engine.memory.schema import spawn_db_thread

        sm_cfg = getattr(context.get("state_manager"), "config", None)
        for event_id, content in pending_embeds:
            spawn_db_thread(
                lambda eid=event_id, text=content, cfg=sm_cfg: _embed_and_store_event(eid, text, cfg),
                name="event-embed",
            )

