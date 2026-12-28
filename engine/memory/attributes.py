"""Attribute, relation, and rule writes for deterministic memory."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.memory.identity import (
    coerce_scoped_session_id,
    create_entity,
    get_entity_id_by_name,
    normalize_memory_event_id,
    resolve_memory_event_id,
)
from engine.memory.schema import _connect, ensure_schema, get_db_connection, owned_write_conn

_DYNAMIC_ATTRIBUTE_SOURCES = frozenset({"analyst", "ese", "system"})

def _cast_attribute_value(val: Any, value_type: str) -> Any:
    vt = value_type or "text"
    if vt == "int":
        return int(val)
    if vt == "float":
        return float(val)
    if vt == "bool":
        return str(val).lower() == "true"
    if vt == "json":
        import json

        try:
            return json.loads(val)
        except Exception:
            return val
    return val

def _is_session_scoped_attribute(key: str) -> bool:
    from engine.analyst.attributes import is_session_scoped_attribute

    return is_session_scoped_attribute(key)

def _find_attribute_supersede_target(
    conn: sqlite3.Connection,
    entity_id: int,
    key: str,
    session_id: Optional[int],
) -> Optional[sqlite3.Row]:
    """Session-dynamic attrs supersede within the same session only."""
    if session_id is not None and _is_session_scoped_attribute(key):
        return conn.execute(
            """
            SELECT id FROM attributes
            WHERE entity_id = ? AND key = ? AND superseded_by IS NULL AND session_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (entity_id, key, session_id),
        ).fetchone()
    return conn.execute(
        "SELECT id FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
        (entity_id, key),
    ).fetchone()

def get_baseline_attributes_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Architect/bootstrap attrs (``session_id IS NULL``) — shared world defaults."""
    if not entity_ids:
        return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in entity_ids)
        cur = conn.execute(
            f"""
            SELECT entity_id, key, value, value_type
            FROM attributes
            WHERE entity_id IN ({placeholders})
              AND superseded_by IS NULL
              AND session_id IS NULL
            """,
            entity_ids,
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            res[row["entity_id"]][row["key"]] = _cast_attribute_value(row["value"], row["value_type"])
        return res
    finally:
        conn.close()

def get_baseline_attribute_sources_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, str]]:
    """``{entity_id: {key: source}}`` for baseline rows, to tell world state from dynamic state."""
    if not entity_ids:
        return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in entity_ids)
        cur = conn.execute(
            f"""
            SELECT entity_id, key, source
            FROM attributes
            WHERE entity_id IN ({placeholders})
              AND superseded_by IS NULL
              AND session_id IS NULL
            """,
            entity_ids,
        )
        res: Dict[int, Dict[str, str]] = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            res[row["entity_id"]][row["key"]] = str(row["source"] or "")
        return res
    finally:
        conn.close()

def get_session_attributes_bulk(
    entity_ids: List[int],
    session_event_id: int,
    max_turn: int = 0,
) -> Dict[int, Dict[str, Any]]:
    """Active session-tagged attributes at ``max_turn`` (fork-aware, per-session isolation)."""
    if not entity_ids or not session_event_id:
        return {}
    ensure_schema()
    max_turn = int(max_turn)
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in entity_ids)
        cur = conn.execute(
            f"""
            SELECT a.entity_id, a.key, a.value, a.value_type
            FROM attributes a
            WHERE a.entity_id IN ({placeholders})
              AND a.session_id = ?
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
            (*entity_ids, session_event_id, max_turn, max_turn),
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            res[row["entity_id"]][row["key"]] = _cast_attribute_value(row["value"], row["value_type"])
        return res
    finally:
        conn.close()

def resolve_entity_attributes_bulk(
    entity_ids: List[int],
    *,
    session_event_id: Optional[int] = None,
    max_turn: int = 0,
) -> Dict[int, Dict[str, Any]]:
    """
    Merge world bootstrap attrs with session-scoped dynamic state.
    Dynamic keys from other sessions never leak in.
    """
    if not entity_ids:
        return {}
    if not session_event_id:
        return get_active_attributes_bulk(entity_ids)

    from engine.analyst.attributes import is_session_scoped_attribute

    baseline = get_baseline_attributes_bulk(entity_ids)
    baseline_sources = get_baseline_attribute_sources_bulk(entity_ids)
    session_attrs = get_session_attributes_bulk(entity_ids, session_event_id, max_turn)
    merged: Dict[int, Dict[str, Any]] = {}
    for eid in entity_ids:
        row = dict(baseline.get(eid) or {})
        sources = baseline_sources.get(eid) or {}
        for key in list(row.keys()):
            # Untagged dynamic writes would otherwise read as world defaults in
            # every session. Architect-authored starting state is world truth
            # and must survive, or a character begins play with no inventory,
            # mood or location on record.
            if is_session_scoped_attribute(key) and sources.get(key) in _DYNAMIC_ATTRIBUTE_SOURCES:
                row.pop(key, None)
        row.update(session_attrs.get(eid) or {})
        merged[eid] = row
    return merged

def resolve_entity_attributes_for_context(
    entity_ids: List[int],
    context: Optional[dict],
) -> Dict[int, Dict[str, Any]]:
    if not entity_ids:
        return {}
    session_event_id = resolve_memory_event_id(context)
    if not session_event_id:
        return get_active_attributes_bulk(entity_ids)
    turn = int((context or {}).get("turn_count") or 0)
    return resolve_entity_attributes_bulk(
        entity_ids,
        session_event_id=session_event_id,
        max_turn=turn,
    )

def set_attribute(entity_id: int, key: str, value: Any, value_type: str, confidence: float = 1.0, source: str = 'manual', session_id: Optional[int] = None, turn_number: Optional[int] = None):
    session_id = coerce_scoped_session_id(session_id)
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old_attr = _find_attribute_supersede_target(conn, entity_id, key, session_id)
        cur = conn.execute(
            "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (entity_id, key, str(value), value_type, confidence, source, session_id, turn_number, int(datetime.now().timestamp())),
        )
        new_id = cur.lastrowid
        if old_attr:
            conn.execute(
                "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                (new_id, old_attr["id"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def _find_relation_supersede_target(
    conn: sqlite3.Connection,
    subject_id: int,
    predicate: str,
    object_id: int,
    session_id: Optional[int],
) -> Optional[sqlite3.Row]:
    if session_id is not None:
        return conn.execute(
            """
            SELECT id FROM relations
            WHERE subject_id = ? AND predicate = ? AND object_id = ?
              AND superseded_by IS NULL AND session_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (subject_id, predicate, object_id, session_id),
        ).fetchone()
    return conn.execute(
        """
        SELECT id FROM relations
        WHERE subject_id = ? AND predicate = ? AND object_id = ?
          AND superseded_by IS NULL AND session_id IS NULL
        """,
        (subject_id, predicate, object_id),
    ).fetchone()

def _coerce_source_turn(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _kept_relation_fields(db: sqlite3.Connection, old_rel: Optional[sqlite3.Row]) -> tuple:
    if old_rel is None:
        return None, None
    prev = db.execute(
        "SELECT visibility, source_turn FROM relations WHERE id = ?",
        (old_rel["id"],),
    ).fetchone()
    if prev is None:
        return None, None
    return prev["visibility"], prev["source_turn"]


def _supersede_other_pair_predicates(
    conn: sqlite3.Connection,
    subject_id: int,
    object_id: int,
    session_id: Optional[int],
    keep_id: Optional[int],
) -> None:
    """Retire every other active predicate for this directed session pair."""
    if session_id is None or keep_id is None:
        return
    conn.execute(
        """
        UPDATE relations
        SET superseded_by = ?
        WHERE subject_id = ? AND object_id = ? AND session_id = ?
          AND superseded_by IS NULL AND id != ?
          AND lower(predicate) NOT IN ('promised', 'holds')
        """,
        (int(keep_id), int(subject_id), int(object_id), session_id, int(keep_id)),
    )


def set_relation(subject_id: int, predicate: str, object_id: int, strength: float = 0.5, valence: str = 'neutral', memo: Optional[str] = None, source: str = 'analyst', session_id: Optional[int] = None, visibility: Optional[str] = None, source_turn: Optional[int] = None, replace_pair: bool = False):
    from engine.relation_visibility import normalize_visibility

    session_id = coerce_scoped_session_id(session_id)
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old_rel = _find_relation_supersede_target(conn, subject_id, predicate, object_id, session_id)
        prev_visibility, prev_turn = _kept_relation_fields(conn, old_rel)
        stored = visibility if visibility is not None else prev_visibility
        stored = normalize_visibility(stored)
        turn = _coerce_source_turn(source_turn)
        if turn is None:
            turn = _coerce_source_turn(prev_turn)
        cur = conn.execute(
            "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, memo, source, session_id, created_at, visibility, source_turn) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (subject_id, predicate, object_id, strength, valence, memo, source, session_id, int(datetime.now().timestamp()), stored, turn),
        )
        new_id = cur.lastrowid
        if old_rel:
            conn.execute(
                "UPDATE relations SET superseded_by = ? WHERE id = ?",
                (new_id, old_rel["id"]),
            )
        if replace_pair:
            _supersede_other_pair_predicates(conn, subject_id, object_id, session_id, new_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def _revert_world_id(world_id: Optional[str]) -> str:
    return str(world_id or "").strip()


def _attribute_rows_for_revert(
    conn: sqlite3.Connection,
    entity_id: int,
    key: str,
    session_id: Optional[int],
    world_id: str,
) -> List[sqlite3.Row]:
    """Active rows this revert may tombstone.

    A named session touches only that playthrough. A bootstrap row
    (``session_id IS NULL``) and any other save stay active. With no session,
    the newest active row is the single deterministic target.
    """
    clauses = ["a.entity_id = ?", "a.key = ?", "a.superseded_by IS NULL"]
    params: List[Any] = [entity_id, key]
    join = ""
    if world_id:
        join = "JOIN entities e ON e.id = a.entity_id"
        clauses.append("e.world_id = ?")
        params.append(world_id)
    if session_id is not None:
        clauses.append("a.session_id = ?")
        params.append(session_id)
    sql = (
        f"SELECT a.id, a.session_id, a.turn_number FROM attributes a {join} "
        f"WHERE {' AND '.join(clauses)} ORDER BY a.id DESC"
    )
    rows = conn.execute(sql, params).fetchall()
    if session_id is None:
        return rows[:1]
    return list(rows)


def _relation_rows_for_revert(
    conn: sqlite3.Connection,
    subject_id: int,
    predicate: str,
    object_id: int,
    session_id: Optional[int],
    world_id: str,
) -> List[sqlite3.Row]:
    clauses = [
        "r.subject_id = ?",
        "r.predicate = ?",
        "r.object_id = ?",
        "r.superseded_by IS NULL",
    ]
    params: List[Any] = [subject_id, predicate, object_id]
    join = ""
    if world_id:
        join = "JOIN entities e ON e.id = r.subject_id"
        clauses.append("e.world_id = ?")
        params.append(world_id)
    if session_id is not None:
        clauses.append("r.session_id = ?")
        params.append(session_id)
    sql = (
        "SELECT r.id, r.session_id, r.source_turn, r.visibility "
        f"FROM relations r {join} "
        f"WHERE {' AND '.join(clauses)} ORDER BY r.id DESC"
    )
    rows = conn.execute(sql, params).fetchall()
    if session_id is None:
        return rows[:1]
    return list(rows)


def snapshot_location_current(session_id: Optional[Any]) -> Dict[int, str]:
    """Active ``location.current`` values for one playthrough.

    A session row wins over a NULL-session bootstrap row for the same entity.
    """
    sid = coerce_scoped_session_id(session_id)
    if sid is None:
        return {}
    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT entity_id, value
            FROM attributes
            WHERE key = 'location.current' AND superseded_by IS NULL
              AND (session_id = ? OR session_id IS NULL)
            ORDER BY CASE WHEN session_id IS NULL THEN 0 ELSE 1 END, id
            """,
            (sid,),
        ).fetchall()
    finally:
        conn.close()
    current: Dict[int, str] = {}
    for row in rows:
        current[int(row["entity_id"])] = str(row["value"] if row["value"] is not None else "")
    return current


def restore_location_current(
    session_id: Optional[Any],
    previous: Dict[int, str],
    *,
    turn_number: Optional[int] = None,
    world_id: Optional[str] = None,
) -> None:
    """Put ``location.current`` back to ``previous`` for this playthrough."""
    sid = coerce_scoped_session_id(session_id)
    if sid is None:
        return
    wanted = {int(eid): str(value) for eid, value in (previous or {}).items()}
    current = snapshot_location_current(sid)
    for eid, value in wanted.items():
        if current.get(eid) != value:
            set_attribute(
                eid,
                "location.current",
                value,
                "text",
                source="system",
                session_id=sid,
                turn_number=turn_number,
            )
    for eid in current:
        if eid not in wanted:
            delete_attribute(eid, "location.current", session_id=sid, world_id=world_id)


def delete_attribute(
    entity_id: int,
    key: str,
    *,
    session_id: Optional[int] = None,
    world_id: Optional[str] = None,
    restore_previous: bool = False,
) -> bool:
    """Remove the active attribute value for an entity key (Analyst revert).

    Marks the active row as superseded by a sentinel so readers omit it.
    ``restore_previous`` brings back the value that row replaced, if there was one:
    undoing "8 silver" on someone who had 5 leaves 5, not none.
    When ``session_id`` is set, only that playthrough's row is cleared.
    Returns True if a row was actually cleared.
    """
    if session_id is not None:
        session_id = coerce_scoped_session_id(session_id)
        if session_id is None:
            return False
    world = _revert_world_id(world_id)
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = _attribute_rows_for_revert(conn, entity_id, key, session_id, world)
        if not rows:
            conn.rollback()
            return False
        newest = rows[0]
        before = conn.execute(
            "SELECT value, value_type FROM attributes "
            "WHERE superseded_by = ? AND id != ? AND value != '' ORDER BY id DESC LIMIT 1",
            (newest["id"], newest["id"]),
        ).fetchone() if restore_previous else None
        cur2 = conn.execute(
            "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) "
            "VALUES (?, ?, ?, ?, 1.0, 'manual_revert', ?, ?, ?)",
            (
                entity_id,
                key,
                before["value"] if before else "",
                before["value_type"] if before else "string",
                newest["session_id"],
                newest["turn_number"],
                int(datetime.now().timestamp()),
            ),
        )
        tombstone_id = cur2.lastrowid
        for row in rows:
            conn.execute(
                "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                (tombstone_id, row["id"]),
            )
        # The empty sentinel is not a new current value for unscoped readers.
        # Session reads still see it as the newest row and skip the blank.
        if not before:
            conn.execute(
                "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                (tombstone_id, tombstone_id),
            )
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def delete_relation(
    subject_id: int,
    predicate: str,
    object_id: int,
    *,
    session_id: Optional[int] = None,
    world_id: Optional[str] = None,
) -> bool:
    """Remove an active relation (Analyst revert). Marks the row superseded.

    When ``session_id`` is set, only that playthrough's edge is cleared.
    Returns True if a row was actually cleared.
    """
    if session_id is not None:
        session_id = coerce_scoped_session_id(session_id)
        if session_id is None:
            return False
    world = _revert_world_id(world_id)
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = _relation_rows_for_revert(
            conn, subject_id, predicate, object_id, session_id, world
        )
        if not rows:
            conn.rollback()
            return False
        newest = rows[0]
        visibility = str(newest["visibility"] or "public")
        cur2 = conn.execute(
            "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, source, session_id, created_at, visibility, source_turn) "
            "VALUES (?, ?, ?, 0, 'neutral', 'manual_revert', ?, ?, ?, ?)",
            (
                subject_id,
                predicate,
                object_id,
                newest["session_id"],
                int(datetime.now().timestamp()),
                visibility,
                newest["source_turn"],
            ),
        )
        tombstone_id = cur2.lastrowid
        for row in rows:
            conn.execute(
                "UPDATE relations SET superseded_by = ? WHERE id = ?",
                (tombstone_id, row["id"]),
            )
        conn.execute(
            "UPDATE relations SET superseded_by = ? WHERE id = ?",
            (tombstone_id, tombstone_id),
        )
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def get_active_attributes(
    entity_id: int,
    session_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Active attribute map for one entity.

    Omit ``session_id`` for today's unscoped read: every active row, including
    other saves and a NULL-session bootstrap row. A named session sees that
    playthrough's rows and a NULL-session bootstrap row, not another save's.
    An explicit session id that does not coerce to a playthrough yields an
    empty map rather than the unscoped read.
    """
    scoped = session_id is not None
    if scoped:
        session_id = coerce_scoped_session_id(session_id)
        if session_id is None:
            return {}
    ensure_schema()
    conn = _connect()
    try:
        if not scoped:
            cur = conn.execute(
                "SELECT key, value, value_type FROM attributes WHERE entity_id = ? AND superseded_by IS NULL",
                (entity_id,),
            )
        else:
            # Bootstrap (session_id IS NULL) still counts. Another save does not.
            # Session rows are applied after the bootstrap row so they win the key.
            cur = conn.execute(
                """
                SELECT key, value, value_type
                FROM attributes
                WHERE entity_id = ? AND superseded_by IS NULL
                  AND (session_id = ? OR session_id IS NULL)
                ORDER BY CASE WHEN session_id IS NULL THEN 0 ELSE 1 END, id
                """,
                (entity_id, session_id),
            )
        attrs = {}
        for row in cur.fetchall():
            val = row['value']
            vt = row['value_type']
            if vt == 'int': val = int(val)
            elif vt == 'float': val = float(val)
            elif vt == 'bool': val = val.lower() == 'true'
            attrs[row['key']] = val
        return attrs
    finally:
        conn.close()

def get_active_rules(scope: str, scope_id: int) -> List[Dict[str, Any]]:
    """Get all active rules for a given scope (world or character)."""
    ensure_schema()
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, scope, scope_id, rule_text, trigger_terms_json, compiled_at, compile_source
            FROM rules
            WHERE scope = ? AND scope_id = ? AND active = TRUE
            ORDER BY id ASC
            """,
            (scope, scope_id),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

def set_rule_triggers(rule_id: int, terms: List[str], *, source: str) -> None:
    """Persist the compiled trigger vocabulary for a rule."""
    ensure_schema()
    cleaned = sorted({str(t).strip().lower() for t in (terms or []) if str(t).strip()})
    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE rules
            SET trigger_terms_json = ?, compiled_at = unixepoch(), compile_source = ?
            WHERE id = ?
            """,
            (json.dumps(cleaned), str(source or "")[:40], int(rule_id)),
        )
        conn.commit()
    finally:
        conn.close()

def clear_rule_triggers(rule_id: int) -> None:
    """Drop a rule's compiled triggers so the gate treats it as always-relevant again."""
    ensure_schema()
    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE rules
            SET trigger_terms_json = NULL, compiled_at = NULL, compile_source = NULL
            WHERE id = ?
            """,
            (int(rule_id),),
        )
        conn.commit()
    finally:
        conn.close()

def add_rule(scope: str, scope_id: int, rule_text: str) -> int:
    """Add a rule. Returns the new rule id."""
    ensure_schema()
    conn = get_db_connection()
    try:
        cur = conn.execute(
            """
            INSERT INTO rules (scope, scope_id, rule_text, active, created_at, updated_at)
            VALUES (?, ?, ?, TRUE, unixepoch(), unixepoch())
            """,
            (scope, scope_id, rule_text.strip()),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()

def update_rule(rule_id: int, rule_text: str) -> None:
    ensure_schema()
    conn = get_db_connection()
    try:
        # Editing the text invalidates the compiled triggers; leaving stale ones would let
        # the gate skip the referee for a rule that now says something else.
        conn.execute(
            """
            UPDATE rules
            SET rule_text = ?, updated_at = unixepoch(),
                trigger_terms_json = NULL, compiled_at = NULL, compile_source = NULL
            WHERE id = ?
            """,
            (rule_text.strip(), rule_id),
        )
        conn.commit()
    finally:
        conn.close()

def delete_rule(rule_id: int) -> None:
    """Soft delete - sets active = FALSE."""
    ensure_schema()
    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE rules SET active = FALSE, updated_at = unixepoch()
            WHERE id = ?
            """,
            (rule_id,),
        )
        conn.commit()
    finally:
        conn.close()

def get_entity_voice(entity_id: int) -> Optional[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM voices WHERE entity_id = ?", (entity_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def get_entity_memos(entity_id: int) -> List[Dict[str, Any]]:
    """World-scoped relation memos for an entity (``relations.memo``)."""
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            """SELECT r.id, r.subject_id, r.predicate, r.object_id, r.memo, r.source,
                      r.session_id, r.created_at, e.name as object_name
               FROM relations r
               JOIN entities e ON r.object_id = e.id
               WHERE r.subject_id = ? AND r.superseded_by IS NULL AND r.session_id IS NULL
                 AND r.memo IS NOT NULL AND trim(r.memo) != ''""",
            (entity_id,),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def get_relationship_memo_text(subject_name: str, object_name: str, *, world_id: str) -> Optional[str]:
    """Authored backstory for this world (``session_id IS NULL`` only).

    Playthrough memos stay on the save that wrote them. The narrator reads
    those through the live relation row. This helper is the card/studio note,
    so another save's memo must not become this save's backstory.
    """
    subject = str(subject_name or "").strip()
    obj = str(object_name or "").strip()
    if not subject or not obj:
        return None
    sub_id = get_entity_id_by_name(subject, world_id=world_id)
    obj_id = get_entity_id_by_name(obj, world_id=world_id)
    if not sub_id or not obj_id:
        return None
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            """SELECT memo FROM relations
               WHERE subject_id = ? AND object_id = ? AND superseded_by IS NULL
                 AND session_id IS NULL
                 AND memo IS NOT NULL AND trim(memo) != ''
               ORDER BY id DESC
               LIMIT 1""",
            (sub_id, obj_id),
        ).fetchone()
        if not row:
            return None
        text = str(row["memo"] or "").strip()
        return text or None
    finally:
        conn.close()

def upsert_relationship_memo(
    subject_name: str,
    object_name: str,
    memo: str,
    session_id: Optional[int] = None,
    *,
    world_id: str,
    predicate: str = "related",
) -> None:
    """Write relationship backstory to world-scoped ``relations.memo``.

    ``session_id`` is ignored so leftover callers cannot stamp the live save.
    Empty memo is a no-op (does not tombstone live session edges).
    """
    subject = str(subject_name or "").strip()
    obj = str(object_name or "").strip()
    text = str(memo or "").strip()
    pred = str(predicate or "related").strip() or "related"
    if not subject or not obj or not text:
        return
    _ = session_id
    sub_id = create_entity(subject, "character", world_id=world_id)
    obj_id = create_entity(obj, "character", world_id=world_id)
    set_relation(sub_id, pred, obj_id, memo=text, source="studio", session_id=None)

def bootstrap_world_to_db(world_name: str, world_data: Dict[str, Any], characters: Dict[str, Any]):
    """
    Initial bootstrap of world rules and characters into the deterministic state layer.
    Called by The Architect (or legacy loader fallback).
    Uses bulk_set_attributes for atomic commit.
    """
    ensure_schema()
    world_concept_id = create_entity(world_name, 'concept', world_id=world_name)
    world_attrs = []
    for key, val in world_data.items():
        if isinstance(val, str):
            world_attrs.append({
                'entity_id': world_concept_id, 'key': f"world.{key}",
                'value': val, 'value_type': 'text', 'source': 'architect'
            })
        elif isinstance(val, dict) and key == 'sections':
            for sk, sv in val.items():
                world_attrs.append({
                    'entity_id': world_concept_id, 'key': f"world.rule.{sk}",
                    'value': str(sv), 'value_type': 'text', 'source': 'architect'
                })
    if world_attrs:
        bulk_set_attributes(world_attrs)

    all_char_attrs = []
    for char_key, cdata in characters.items():
        is_player = cdata.get('type') == 'persona' or char_key == 'player'
        char_id = create_entity(
            cdata.get('name', char_key), 'character', is_player=is_player, world_id=world_name
        )

        stats = cdata.get('state', {}).get('stats', {})
        for sk, sv in stats.items():
            all_char_attrs.append({
                'entity_id': char_id, 'key': f"vitals.{sk}",
                'value': sv, 'value_type': 'int' if isinstance(sv, int) else 'float',
                'source': 'architect'
            })

        for fld in ['appearance', 'personality', 'speech_style', 'combat_behavior']:
            val = cdata.get(fld)
            if val:
                all_char_attrs.append({
                    'entity_id': char_id, 'key': f"profile.{fld}",
                    'value': val, 'value_type': 'text', 'source': 'architect'
                })

        inv = cdata.get('state', {}).get('inventory', [])
        if not inv:
            inv = cdata.get('inventory') or []
        if inv:
            all_char_attrs.append({
                'entity_id': char_id, 'key': 'inventory.json',
                'value': json.dumps(inv), 'value_type': 'text', 'source': 'architect'
            })

        techs = cdata.get('base_techniques') or []
        if techs:
            all_char_attrs.append({
                'entity_id': char_id, 'key': 'techniques.base',
                'value': json.dumps(techs), 'value_type': 'text', 'source': 'architect'
            })
        unlocked = (cdata.get('state') or {}).get('unlocked_techniques') or []
        if unlocked:
            all_char_attrs.append({
                'entity_id': char_id, 'key': 'techniques.unlocked',
                'value': json.dumps(unlocked), 'value_type': 'text', 'source': 'architect'
            })
    if all_char_attrs:
        bulk_set_attributes(all_char_attrs)

    from engine.agenda_manager import seed_agendas_from_characters

    try:
        seed_agendas_from_characters(world_name, characters)
    except Exception as exc:
        print(f"[state] agenda seed failed during bootstrap for '{world_name}': {exc}")


def _desired_world_attr_keys(world_data: Dict[str, Any]) -> Dict[str, str]:
    """Map SQLite attribute keys to authored string values (bootstrap layout)."""
    out: Dict[str, str] = {}
    data = world_data if isinstance(world_data, dict) else {}
    for key, val in data.items():
        if isinstance(val, str) and val.strip():
            out[f"world.{key}"] = val
        elif isinstance(val, dict) and key == "sections":
            for sk, sv in val.items():
                if isinstance(sv, str) and sv.strip():
                    out[f"world.rule.{sk}"] = sv
    return out


def sync_world_rules_to_db(world_data: Dict[str, Any], *, world_id: str) -> int:
    """Keep SQLite ``world.*`` attributes aligned with authored ``world.json``.

    Bootstrap only ran when the world concept entity was missing, so later lore edits
    updated RAM ``StateManager.world_rules`` and never the attributes table. Locations
    and hard rules already re-sync on every load; this is the same for world prose.
    """
    wid = str(world_id or "").strip()
    if not wid:
        return 0
    ensure_schema()
    eid = get_entity_id_by_name(wid, world_id=wid)
    if eid is None:
        eid = create_entity(wid, "concept", world_id=wid)
    if eid is None:
        return 0

    desired = _desired_world_attr_keys(world_data)
    current = get_active_attributes(int(eid))
    # Tombstoned keys remain as empty active rows; do not treat them as live or
    # re-delete them on every subsequent load.
    current_world_keys = {
        k for k, v in current.items()
        if str(k).startswith("world.") and str(v or "").strip()
    }

    rows = []
    for key, val in desired.items():
        if current.get(key) == val:
            continue
        rows.append({
            "entity_id": int(eid),
            "key": key,
            "value": val,
            "value_type": "text",
            "source": "architect",
        })
    if rows:
        bulk_set_attributes(rows)

    stale = current_world_keys - set(desired)
    for key in stale:
        delete_attribute(int(eid), key)
    return len(desired)


def _purge_entity_graph(conn: sqlite3.Connection, entity_ids: List[int]) -> Dict[str, int]:
    """Delete entity-scoped rows. Does not touch episodic events or save sessions."""
    counts: Dict[str, int] = {}
    if not entity_ids:
        return counts
    placeholders = ",".join("?" * len(entity_ids))
    scoped = [
        ("attributes", f"DELETE FROM attributes WHERE entity_id IN ({placeholders})", entity_ids),
        (
            "relations",
            f"DELETE FROM relations WHERE subject_id IN ({placeholders}) "
            f"OR object_id IN ({placeholders})",
            entity_ids + entity_ids,
        ),
        ("agendas", f"DELETE FROM agendas WHERE entity_id IN ({placeholders})", entity_ids),
        ("voices", f"DELETE FROM voices WHERE entity_id IN ({placeholders})", entity_ids),
        ("rules", f"DELETE FROM rules WHERE scope_id IN ({placeholders})", entity_ids),
    ]
    for label, sql, params in scoped:
        try:
            counts[label] = conn.execute(sql, params).rowcount
        except sqlite3.OperationalError as exc:
            print(f"[state] entity purge skipped {label}: {exc}")
    counts["entities"] = conn.execute(
        f"DELETE FROM entities WHERE id IN ({placeholders})",
        entity_ids,
    ).rowcount
    return counts

def purge_world_from_db(world_name: str) -> Dict[str, int]:
    """Drop the canonical entity graph a world bootstrapped, and everything hanging off it.

    Counterpart to :func:`bootstrap_world_to_db`. Deleting a world folder used to leave
    its entities, attributes, relations and compiled rules behind forever; because
    ``entities`` is uniquely indexed on ``(world_id, name COLLATE NOCASE)``, re-creating a
    world with the same slug would then silently re-attach to the orphaned graph and
    inherit stale vitals and relationships.

    Episodic ``events`` are deliberately untouched: they are keyed by memory session, not
    by world, and are removed through ``delete_session_memory`` when a save is deleted.
    """
    wid = str(world_name or "").strip()
    counts: Dict[str, int] = {}
    if not wid:
        return counts

    ensure_schema()
    conn = _connect()
    try:
        entity_ids = [
            int(row["id"])
            for row in conn.execute(
                "SELECT id FROM entities WHERE world_id = ?", (wid,)
            ).fetchall()
        ]
        if not entity_ids:
            return counts

        conn.execute("BEGIN IMMEDIATE")
        counts.update(_purge_entity_graph(conn, entity_ids))
        try:
            counts["memory_sessions"] = conn.execute(
                f"DELETE FROM memory_sessions WHERE world_id IN ({','.join('?' * len(entity_ids))})",
                entity_ids,
            ).rowcount
        except sqlite3.OperationalError as exc:
            print(f"[state] world purge skipped memory_sessions for '{wid}': {exc}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return counts


def purge_character_from_db(world_id: str, character_name: str) -> Dict[str, int]:
    """Drop one character entity and everything hanging off it in that world.

    Unique ``(world_id, name)`` would otherwise re-attach stale vitals and relations
    when the same card is linked again. Episodic ``events`` stay: they belong to the
    playthrough, not the authored card.
    """
    wid = str(world_id or "").strip()
    name = str(character_name or "").strip()
    counts: Dict[str, int] = {}
    if not wid or not name:
        return counts

    ensure_schema()
    eid = get_entity_id_by_name(name, world_id=wid)
    if eid is None:
        return counts

    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        counts.update(_purge_entity_graph(conn, [int(eid)]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return counts


def push_state_to_db(
    character: Dict[str, Any],
    session_id: Any = None,
    turn_number: Optional[int] = None,
    *,
    world_id: str,
    conn: Optional[sqlite3.Connection] = None,
):
    """
    Push engine-modified state (like DoT damage or cooldowns) to the DB.
    Uses bulk_set_attributes for atomic single-transaction commit.

    Callers pass either the integer scoped id or the raw string memory_session_id, so the
    reference is normalized here rather than at each call site.
    """
    name = character.get("name")
    eid = get_entity_id_by_name(name, world_id=world_id, conn=conn)
    if not eid:
        return

    session_id = coerce_scoped_session_id(session_id)
    changes = []
    stats = character.get("state", {}).get("stats", {})
    for sk, sv in stats.items():
        changes.append({
            'entity_id': eid, 'key': f"vitals.{sk}",
            'value': sv, 'value_type': 'int' if isinstance(sv, int) else 'float',
            'source': 'system', 'session_id': session_id, 'turn_number': turn_number
        })

    statuses = character.get("state", {}).get("status_effects", {})
    for sk, sv in statuses.items():
        changes.append({
            'entity_id': eid, 'key': f"status.{sk}",
            'value': sv, 'value_type': 'int',
            'source': 'system', 'session_id': session_id, 'turn_number': turn_number
        })

    conditions = character.get("state", {}).get("conditions", [])
    if conditions:
        changes.append({
            'entity_id': eid, 'key': 'status.conditions',
            'value': ','.join(conditions), 'value_type': 'text',
            'source': 'system', 'session_id': session_id, 'turn_number': turn_number
        })

    if changes:
        bulk_set_attributes(changes, conn=conn)

def get_active_relations(session_id: Optional[Any] = None, context: Optional[dict] = None) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        query = """SELECT s.name as subject, r.predicate, o.name as object, r.strength, r.valence, r.memo, r.visibility, r.source_turn
                   FROM relations r 
                   JOIN entities s ON r.subject_id = s.id 
                   JOIN entities o ON r.object_id = o.id 
                   WHERE r.superseded_by IS NULL
                     AND NOT (r.predicate = 'holds' AND COALESCE(r.strength, 0) <= 0)"""
        params: tuple = ()
        if session_id is not None and str(session_id).strip():
            sid = normalize_memory_event_id(session_id, context)
            query += " AND r.session_id = ?"
            params = (sid,)
        cur = conn.execute(query, params) if params else conn.execute(query)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def bulk_set_attributes(changes: List[Dict[str, Any]], conn: Optional[sqlite3.Connection] = None):
    if not changes:
        return
    ensure_schema()
    with owned_write_conn(conn) as db:
        ts = int(datetime.now().timestamp())
        for row in changes:
            entity_id = row['entity_id']
            key = row['key']
            value = str(row['value'])
            value_type = row['value_type']
            confidence = row.get('confidence', 1.0)
            source = row.get('source', 'analyst')
            session_id = coerce_scoped_session_id(row.get('session_id'))
            turn_number = row.get('turn_number')

            old_attr = _find_attribute_supersede_target(db, entity_id, key, session_id)

            cur = db.execute(
                "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entity_id, key, value, value_type, confidence, source, session_id, turn_number, ts)
            )
            new_id = cur.lastrowid

            if old_attr:
                db.execute(
                    "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                    (new_id, old_attr['id'])
                )

def bulk_set_relations(changes: List[Dict[str, Any]], conn: Optional[sqlite3.Connection] = None):
    if not changes:
        return
    from engine.relation_visibility import normalize_visibility

    ensure_schema()
    with owned_write_conn(conn) as db:
        ts = int(datetime.now().timestamp())
        for row in changes:
            subject_id = row['subject_id']
            predicate = row['predicate']
            object_id = row['object_id']
            strength = row.get('strength', 0.5)
            valence = row.get('valence', 'neutral')
            memo = row.get('memo')
            source = row.get('source', 'analyst')
            session_id = coerce_scoped_session_id(row.get('session_id'))

            old_rel = _find_relation_supersede_target(
                db, subject_id, predicate, object_id, session_id
            )
            stored = row.get("visibility") if "visibility" in row else None
            prev_visibility = None
            prev_turn = None
            if old_rel is not None:
                prev_visibility, prev_turn = _kept_relation_fields(db, old_rel)
            if stored is None:
                stored = prev_visibility
            stored = normalize_visibility(stored)
            turn = _coerce_source_turn(row.get("source_turn")) if "source_turn" in row else None
            if turn is None:
                turn = _coerce_source_turn(prev_turn)

            cur = db.execute(
                "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, memo, source, session_id, created_at, visibility, source_turn) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (subject_id, predicate, object_id, strength, valence, memo, source, session_id, ts, stored, turn)
            )
            new_id = cur.lastrowid

            if old_rel:
                db.execute(
                    "UPDATE relations SET superseded_by = ? WHERE id = ?",
                    (new_id, old_rel['id'])
                )
            if row.get("replace_pair"):
                _supersede_other_pair_predicates(
                    db, subject_id, object_id, session_id, new_id
                )

def get_active_attributes_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    if not entity_ids: return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ','.join('?' for _ in entity_ids)
        cur = conn.execute(
            f"SELECT entity_id, key, value, value_type FROM attributes WHERE entity_id IN ({placeholders}) AND superseded_by IS NULL",
            entity_ids
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            val = row['value']
            vt = row['value_type']
            if vt == 'int': val = int(val)
            elif vt == 'float': val = float(val)
            elif vt == 'bool': val = val.lower() == 'true'
            elif vt == 'json':
                import json
                try: val = json.loads(val)
                except: pass
            res[row['entity_id']][row['key']] = val
        return res
    finally:
        conn.close()

