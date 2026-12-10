"""Analyst cap overflow. Proposals, not campaign truth.

Rows here are the extractions ``split_capped_extractions`` cut. They are not
events, so replay and episodic search never read them. A Keep applies one row
through the existing ledger path and records a decision on the session that
asked.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

KEEPABLE_ARCHIVE_TYPES = frozenset({
    "attribute",
    "relation",
    "milestone",
    "secret_discover",
    "lore_invalidate",
})


def _payloads(rows: Iterable[Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        if isinstance(row, dict):
            out.append(dict(row))
    return out


def write_analyst_archive(
    session_id: int,
    source_turn: int,
    payloads: Iterable[Any],
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> int:
    """Replace this turn's overflow rows. Decisions for those ordinals are cleared.

    An empty payload list deletes the turn's archive. Pass a connection when
    the caller already holds ``memory_transaction``.
    """
    from engine.memory.schema import ensure_schema, memory_transaction

    sid = int(session_id)
    turn = int(source_turn)
    rows = _payloads(payloads)
    now = int(time.time())

    def _write(db: sqlite3.Connection) -> int:
        db.execute(
            """
            DELETE FROM analyst_archive_decisions
            WHERE source_session_id = ? AND source_turn = ?
            """,
            (sid, turn),
        )
        db.execute(
            "DELETE FROM analyst_archive_items WHERE session_id = ? AND source_turn = ?",
            (sid, turn),
        )
        for ordinal, payload in enumerate(rows):
            db.execute(
                """
                INSERT INTO analyst_archive_items
                    (session_id, source_turn, ordinal, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sid, turn, ordinal, json.dumps(payload, default=str), now),
            )
        return len(rows)

    if conn is not None:
        return _write(conn)
    ensure_schema()
    with memory_transaction() as db:
        return _write(db)


def purge_archive_at_turn(
    session_id: int,
    turn_number: int,
    *,
    conn: sqlite3.Connection,
) -> None:
    sid = int(session_id)
    turn = int(turn_number)
    conn.execute(
        """
        DELETE FROM analyst_archive_decisions
        WHERE source_session_id = ? AND source_turn = ?
        """,
        (sid, turn),
    )
    conn.execute(
        """
        DELETE FROM analyst_archive_decisions
        WHERE decided_on_session = ? AND decided_turn = ?
        """,
        (sid, turn),
    )
    conn.execute(
        "DELETE FROM analyst_archive_items WHERE session_id = ? AND source_turn = ?",
        (sid, turn),
    )


def purge_archive_after_turn(
    session_id: int,
    target_turn: int,
    *,
    conn: sqlite3.Connection,
) -> None:
    """Drop overflow from later turns, and reopen decisions made after the anchor."""
    sid = int(session_id)
    turn = int(target_turn)
    conn.execute(
        "DELETE FROM analyst_archive_items WHERE session_id = ? AND source_turn > ?",
        (sid, turn),
    )
    conn.execute(
        """
        DELETE FROM analyst_archive_decisions
        WHERE source_session_id = ? AND source_turn > ?
        """,
        (sid, turn),
    )
    conn.execute(
        """
        DELETE FROM analyst_archive_decisions
        WHERE decided_on_session = ? AND decided_turn > ?
        """,
        (sid, turn),
    )


def _decision_map(
    db: sqlite3.Connection,
    decided_on_session: int,
) -> Dict[Tuple[int, int, int], str]:
    rows = db.execute(
        """
        SELECT source_session_id, source_turn, ordinal, status
        FROM analyst_archive_decisions
        WHERE decided_on_session = ?
        """,
        (int(decided_on_session),),
    ).fetchall()
    out: Dict[Tuple[int, int, int], str] = {}
    for row in rows:
        out[(int(row["source_session_id"]), int(row["source_turn"]), int(row["ordinal"]))] = str(
            row["status"] or ""
        )
    return out


def list_archive(
    segments: Sequence[Tuple[int, int, int]],
    *,
    decided_on_session: int,
    pending_only: bool = True,
) -> List[Dict[str, Any]]:
    """Visible overflow for a playthrough.

    ``segments`` are ``(session_event_id, turn_start, turn_end)`` in lineage
    order, the same ranges episodic recall uses. A decision counts only on
    ``decided_on_session``, so a branch can keep a row the parent still shows
    as pending.
    """
    from engine.memory.schema import _connect, ensure_schema

    ensure_schema()
    viewer = int(decided_on_session)
    conn = _connect()
    try:
        decisions = _decision_map(conn, viewer)
        items: List[Dict[str, Any]] = []
        for event_id, turn_start, turn_end in segments:
            sid = int(event_id)
            if sid <= 0 or int(turn_end) < int(turn_start):
                continue
            rows = conn.execute(
                """
                SELECT session_id, source_turn, ordinal, payload_json
                FROM analyst_archive_items
                WHERE session_id = ? AND source_turn >= ? AND source_turn <= ?
                ORDER BY source_turn ASC, ordinal ASC
                """,
                (sid, int(turn_start), int(turn_end)),
            ).fetchall()
            for row in rows:
                key = (int(row["session_id"]), int(row["source_turn"]), int(row["ordinal"]))
                status = decisions.get(key) or "pending"
                if pending_only and status != "pending":
                    continue
                try:
                    payload = json.loads(row["payload_json"] or "{}")
                except (TypeError, ValueError):
                    payload = {}
                if not isinstance(payload, dict):
                    payload = {}
                kind = str(payload.get("type") or "")
                items.append(
                    {
                        "source_session_id": key[0],
                        "source_turn": key[1],
                        "ordinal": key[2],
                        "status": status,
                        "type": kind,
                        "keepable": kind in KEEPABLE_ARCHIVE_TYPES,
                        "payload": payload,
                    }
                )
        return items
    finally:
        conn.close()


def archive_segments_for_context(context: Dict[str, Any]) -> Tuple[List[Tuple[int, int, int]], int]:
    from engine.memory.replay import episodic_lineage_scope
    from engine.memory_store import resolve_memory_event_id

    viewer = int(resolve_memory_event_id(context) or 0)
    save_id = str(context.get("memory_session_id") or "").strip()
    segments = episodic_lineage_scope(save_id, context) if save_id else []
    if not segments and viewer > 0:
        try:
            end = int(context.get("turn_count") or 0)
        except (TypeError, ValueError):
            end = 0
        segments = [(viewer, 0, max(end, 0))]
    return segments, viewer


def _load_item(
    db: sqlite3.Connection,
    source_session_id: int,
    source_turn: int,
    ordinal: int,
) -> Optional[Dict[str, Any]]:
    row = db.execute(
        """
        SELECT payload_json FROM analyst_archive_items
        WHERE session_id = ? AND source_turn = ? AND ordinal = ?
        """,
        (int(source_session_id), int(source_turn), int(ordinal)),
    ).fetchone()
    if not row:
        return None
    try:
        payload = json.loads(row["payload_json"] or "{}")
    except (TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _record_decision(
    db: sqlite3.Connection,
    *,
    decided_on_session: int,
    source_session_id: int,
    source_turn: int,
    ordinal: int,
    status: str,
    decided_turn: int,
) -> None:
    db.execute(
        """
        INSERT INTO analyst_archive_decisions
            (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(decided_on_session, source_session_id, source_turn, ordinal)
        DO UPDATE SET status = excluded.status, decided_turn = excluded.decided_turn
        """,
        (
            int(decided_on_session),
            int(source_session_id),
            int(source_turn),
            int(ordinal),
            status,
            int(decided_turn),
        ),
    )


def dismiss_archive_item(
    context: Dict[str, Any],
    *,
    source_session_id: int,
    source_turn: int,
    ordinal: int,
) -> Dict[str, Any]:
    from engine.memory.schema import ensure_schema, memory_transaction

    segments, viewer = archive_segments_for_context(context)
    if viewer <= 0:
        return {"status": "error", "flag": "no_session"}
    if not _segment_covers(segments, source_session_id, source_turn):
        return {"status": "error", "flag": "not_visible"}
    try:
        decided_turn = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        decided_turn = 0
    ensure_schema()
    with memory_transaction() as db:
        payload = _load_item(db, source_session_id, source_turn, ordinal)
        if payload is None:
            return {"status": "error", "flag": "not_found"}
        existing = _decision_map(db, viewer).get(
            (int(source_session_id), int(source_turn), int(ordinal))
        )
        if existing == "dismissed":
            return {"status": "dismissed", "already": True}
        _record_decision(
            db,
            decided_on_session=viewer,
            source_session_id=source_session_id,
            source_turn=source_turn,
            ordinal=ordinal,
            status="dismissed",
            decided_turn=decided_turn,
        )
    return {"status": "dismissed"}


def _segment_covers(
    segments: Sequence[Tuple[int, int, int]],
    source_session_id: int,
    source_turn: int,
) -> bool:
    sid = int(source_session_id)
    turn = int(source_turn)
    for event_id, start, end in segments:
        if int(event_id) == sid and int(start) <= turn <= int(end):
            return True
    return False


def _current_attribute_value(entity_id: int, key: str, session_id: int) -> Any:
    from engine.memory.schema import _connect, ensure_schema

    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT value FROM attributes
            WHERE entity_id = ? AND key = ? AND session_id = ? AND superseded_by IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (int(entity_id), key, int(session_id)),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return row["value"]


def keep_archive_item(
    context: Dict[str, Any],
    *,
    source_session_id: int,
    source_turn: int,
    ordinal: int,
) -> Dict[str, Any]:
    """Apply one overflow row at the current turn. A second Keep does not write again."""
    from engine.analyst.attributes import inventory_precondition_conflict, is_allowed_analyst_attribute
    from engine.memory.schema import ensure_schema, memory_transaction
    from engine.memory_store import ensure_memory_event_id, get_entity_id_by_name, world_id_from_context

    segments, viewer = archive_segments_for_context(context)
    if viewer <= 0:
        viewer = int(ensure_memory_event_id(context) or 0)
        segments, viewer = archive_segments_for_context(context)
    if viewer <= 0:
        return {"status": "error", "flag": "no_session"}
    if not _segment_covers(segments, source_session_id, source_turn):
        return {"status": "error", "flag": "not_visible"}

    ensure_schema()
    with memory_transaction() as db:
        payload = _load_item(db, source_session_id, source_turn, ordinal)
        if payload is None:
            return {"status": "error", "flag": "not_found"}
        existing = _decision_map(db, viewer).get(
            (int(source_session_id), int(source_turn), int(ordinal))
        )
        if existing == "kept":
            return {"status": "kept", "already": True}
        kind = str(payload.get("type") or "")
        if kind not in KEEPABLE_ARCHIVE_TYPES:
            return {"status": "error", "flag": "not_keepable"}

    try:
        decided_turn = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        decided_turn = 0
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = "isolated"

    decision = {
        "viewer": viewer,
        "source_session_id": int(source_session_id),
        "source_turn": int(source_turn),
        "ordinal": int(ordinal),
        "decided_turn": decided_turn,
    }
    applied = _apply_kept_payload(
        context,
        payload,
        world_id=world_id,
        session_id=viewer,
        turn_number=decided_turn,
        is_allowed_analyst_attribute=is_allowed_analyst_attribute,
        inventory_precondition_conflict=inventory_precondition_conflict,
        get_entity_id_by_name=get_entity_id_by_name,
        decision=decision,
    )
    if applied.get("status") != "kept" or applied.get("already"):
        return applied
    if kind in ("attribute", "relation", "milestone", "secret_discover", "lore_invalidate"):
        # Attribute, relation, and milestone commit the decision with the payload.
        # Secret and lore record the decision before the live context is updated.
        return applied

    with memory_transaction() as db:
        again = _decision_map(db, viewer).get(
            (int(source_session_id), int(source_turn), int(ordinal))
        )
        if again == "kept":
            return {"status": "kept", "already": True}
        _record_decision(
            db,
            decided_on_session=viewer,
            source_session_id=source_session_id,
            source_turn=source_turn,
            ordinal=ordinal,
            status="kept",
            decided_turn=decided_turn,
        )
    return applied


def _commit_keep_decision(decision: Optional[Dict[str, Any]]) -> str:
    """Write the Keep row before the live context changes.

    Returns ``already`` when this item was kept, ``recorded`` when this call
    wrote the row. No decision dict means there is nothing to record.
    """
    if not decision:
        return "recorded"
    from engine.memory.schema import memory_transaction

    key = (
        int(decision["source_session_id"]),
        int(decision["source_turn"]),
        int(decision["ordinal"]),
    )
    with memory_transaction() as db:
        if _decision_map(db, int(decision["viewer"])).get(key) == "kept":
            return "already"
        _record_decision(
            db,
            decided_on_session=int(decision["viewer"]),
            source_session_id=int(decision["source_session_id"]),
            source_turn=int(decision["source_turn"]),
            ordinal=int(decision["ordinal"]),
            status="kept",
            decided_turn=int(decision["decided_turn"]),
        )
    return "recorded"


def _apply_kept_payload(
    context: Dict[str, Any],
    payload: Dict[str, Any],
    *,
    world_id: str,
    session_id: int,
    turn_number: int,
    is_allowed_analyst_attribute,
    inventory_precondition_conflict,
    get_entity_id_by_name,
    decision: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    kind = str(payload.get("type") or "")
    change = dict(payload)
    change["committed"] = True

    if kind == "attribute":
        attribute = str(change.get("attribute") or "").strip()
        entity_name = str(change.get("entity") or "").strip()
        if not is_allowed_analyst_attribute(attribute):
            return {"status": "error", "flag": "disallowed_key"}
        eid = get_entity_id_by_name(entity_name, world_id=world_id)
        if not eid:
            return {"status": "error", "flag": "entity_not_found"}
        current = _current_attribute_value(int(eid), attribute, session_id)
        conflict = inventory_precondition_conflict(
            attribute, change.get("old_value"), current, change.get("new_value")
        )
        if conflict:
            return {"status": "error", "flag": "contradiction"}
        change["_entity_id"] = int(eid)
        return _apply_ese_one(
            context, change, session_id=session_id, turn_number=turn_number, decision=decision
        )

    if kind == "relation":
        subject = str(change.get("subject") or "").strip()
        obj = str(change.get("object") or "").strip()
        predicate = str(change.get("predicate") or "").strip()
        if not subject or not obj or not predicate:
            return {"status": "error", "flag": "incomplete"}
        subj_id = get_entity_id_by_name(subject, world_id=world_id)
        obj_id = get_entity_id_by_name(obj, world_id=world_id)
        if not subj_id or not obj_id:
            return {"status": "error", "flag": "entity_not_found"}
        change["_subject_id"] = int(subj_id)
        change["_object_id"] = int(obj_id)
        return _apply_ese_one(
            context, change, session_id=session_id, turn_number=turn_number, decision=decision
        )

    if kind == "milestone":
        if not str(change.get("content") or "").strip():
            return {"status": "error", "flag": "incomplete"}
        return _apply_ese_one(
            context, change, session_id=session_id, turn_number=turn_number, decision=decision
        )

    if kind == "secret_discover":
        from engine.analyst.epistemic_context import authored_secret_id_map
        from engine.secrets import record_discovery

        raw_sid = str(change.get("secret_id") or "").strip()
        entity_name = str(change.get("entity") or "").strip()
        canon = authored_secret_id_map(context).get(raw_sid.lower()) if raw_sid else None
        if not entity_name or not canon:
            return {"status": "error", "flag": "unknown_secret_id"}
        if not get_entity_id_by_name(entity_name, world_id=world_id):
            return {"status": "error", "flag": "entity_not_found"}
        staged = copy.deepcopy(context.get("_secret_discoveries") or {})
        if not isinstance(staged, dict):
            staged = {}
        probe = {"_secret_discoveries": staged}
        if not record_discovery(probe, canon, entity_name):
            return {"status": "error", "flag": "not_applied"}
        if _commit_keep_decision(decision) == "already":
            return {"status": "kept", "already": True}
        context["_secret_discoveries"] = probe.get("_secret_discoveries") or {}
        return {"status": "kept", "type": kind}

    if kind == "lore_invalidate":
        from engine.analyst.epistemic_context import nce_enabled_entry_id_set
        from engine.nce.session_overrides import apply_lore_mutes

        enabled = nce_enabled_entry_id_set(context)
        entry_ids = [str(x).strip() for x in (change.get("entry_ids") or []) if str(x).strip()]
        unknown = [eid for eid in entry_ids if eid not in enabled]
        if not entry_ids or unknown:
            return {"status": "error", "flag": "unknown_lore_id"}
        staged_mutes = copy.deepcopy(context.get("nce_muted_entries") or {})
        if not isinstance(staged_mutes, dict):
            staged_mutes = {}
        probe = {"nce_muted_entries": staged_mutes}
        applied_ids = apply_lore_mutes(
            probe,
            entry_ids,
            turn_number,
            reason=str(change.get("reason") or change.get("content") or "lore_invalidate"),
            source="archive",
        )
        if not applied_ids:
            return {"status": "error", "flag": "not_applied"}
        if _commit_keep_decision(decision) == "already":
            return {"status": "kept", "already": True}
        context["nce_muted_entries"] = probe.get("nce_muted_entries") or {}
        return {"status": "kept", "type": kind}

    return {"status": "error", "flag": "not_keepable"}


def _apply_ese_one(
    context: Dict[str, Any],
    change: Dict[str, Any],
    *,
    session_id: int,
    turn_number: int,
    decision: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Apply one op and, when asked, record Keep in that same commit.

    ``apply_ese_ops`` opens its own connection when it persists. Running the
    RAM apply first, then persisting and recording the decision on one
    connection, means a crash cannot leave the payload applied while status
    stays pending.
    """
    from engine.ese.persist import persist_applied_ese_ops
    from engine.ese.work import _ese_work_context, _publish_ese_work
    from engine.ese_apply import apply_ese_ops
    from engine.memory.schema import memory_transaction

    before = _attribute_row_count(session_id)
    work = _ese_work_context(context)
    ese_out = apply_ese_ops(
        [change],
        work,
        session_id=session_id,
        turn_number=turn_number,
        persist_changes=False,
    )
    applied = [op for op in (ese_out.get("applied_ops") or []) if isinstance(op, dict)]
    if not applied:
        flag = str(change.get("flag") or "not_applied")
        return {"status": "error", "flag": flag}

    already = False
    with memory_transaction() as db:
        if decision is not None:
            key = (
                int(decision["source_session_id"]),
                int(decision["source_turn"]),
                int(decision["ordinal"]),
            )
            if _decision_map(db, int(decision["viewer"])).get(key) == "kept":
                already = True
        if not already:
            persist_applied_ese_ops(
                ese_out,
                work,
                session_id=session_id,
                turn_number=turn_number,
                push_character_vitals=True,
                conn=db,
            )
            if decision is not None:
                _record_decision(
                    db,
                    decided_on_session=int(decision["viewer"]),
                    source_session_id=int(decision["source_session_id"]),
                    source_turn=int(decision["source_turn"]),
                    ordinal=int(decision["ordinal"]),
                    status="kept",
                    decided_turn=int(decision["decided_turn"]),
                )
    if already:
        return {"status": "kept", "already": True}
    _publish_ese_work(context, work)
    after = _attribute_row_count(session_id)
    return {
        "status": "kept",
        "type": str(change.get("type") or ""),
        "attribute_rows_added": max(0, after - before),
    }


def _attribute_row_count(session_id: int) -> int:
    from engine.memory.schema import _connect, ensure_schema

    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM attributes WHERE session_id = ?",
            (int(session_id),),
        ).fetchone()
        return int(row["n"] if row else 0)
    finally:
        conn.close()
