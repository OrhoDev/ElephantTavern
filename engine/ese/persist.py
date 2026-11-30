"""ESE submodule."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

from engine.ese.combat import _write_combat_active_attr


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
    ``combat_active`` on the context it is given.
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
        return _raw_log_event(*args, **kwargs)
    world_id_from_context = ese.world_id_from_context

    from engine.context import get_active_character
    from engine.memory_store import push_state_to_db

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

    def _write(db: sqlite3.Connection) -> None:
        attr_batch: List[Dict[str, Any]] = []
        rel_batch: List[Dict[str, Any]] = []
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
                attr_batch.append(
                    {
                        "entity_id": eid,
                        "key": attribute,
                        "value": new_val,
                        "value_type": val_type,
                        "confidence": float(change.get("confidence") or 1.0),
                        "source": "analyst",
                        "session_id": session_id,
                        "turn_number": turn_no,
                    }
                )
            elif op_type == "relation":
                subj_id = change.get("_subject_id")
                obj_id = change.get("_object_id")
                predicate = change.get("predicate")
                if not subj_id or not obj_id or not predicate:
                    continue
                rel_batch.append(
                    {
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
                )
            elif op_type == "milestone":
                content = str(change.get("content") or "").strip()
                if content:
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
                content = str(change.get("_milestone_content") or "").strip()
                if not content:
                    who = str(change.get("entity") or "").strip()
                    content = f"{who} completed arc: {goal}" if who else f"agenda:{agenda_key}"
                if content:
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
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="combat_state",
                    content=f"combat_active={bool(change.get('combat_active'))}"
                    + (f" — {evidence}" if evidence else ""),
                    witnesses=witnesses,
                    conn=db,
                )
            elif op_type == "spawn_entity":
                spawned_name = change.get("spawned_name") or change.get("entity_id")
                spawned_char = get_active_character(context, str(spawned_name or ""))
                if spawned_char and not push_character_vitals:
                    push_state_to_db(
                        spawned_char,
                        session_id=session_id,
                        turn_number=turn_no,
                        world_id=world_id_from_context(context),
                        conn=db,
                    )
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="spawn_entity",
                    content=f"Spawned {spawned_name} into scene.",
                    witnesses=witnesses,
                    conn=db,
                )
            elif op_type == "despawn_entity":
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="despawn_entity",
                    content=f"Removed {change.get('despawned_name') or change.get('entity_id')} from scene.",
                    witnesses=witnesses,
                    conn=db,
                )
        if attr_batch:
            bulk_set_attributes(attr_batch, conn=db)
        if rel_batch:
            bulk_set_relations(rel_batch, conn=db)
        if applied and "combat_active" in context:
            _write_combat_active_attr(
                context,
                bool(context.get("combat_active")),
                session_id=session_id,
                turn_number=turn_no,
                conn=db,
            )
        if applied and not replay_mode:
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
                push_state_to_db(
                    char,
                    session_id=session_id,
                    turn_number=turn_no,
                    world_id=world_id,
                    conn=db,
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

