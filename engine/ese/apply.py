"""ESE submodule."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set

from engine.analyst.attributes import (
    is_allowed_analyst_attribute,
    is_mood_attribute,
)
from engine.memory_store import get_entity_id_by_name, world_id_from_context
from engine.vitals_apply import apply_vitals_delta

from engine.ese.attributes import (
    _apply_inventory_attribute,
    _apply_technique_unlock_attribute,
    _known_status_value,
)
from engine.ese.combat import _derive_combat_active
from engine.ese.work import _ese_work_context, _publish_ese_work


def _finalize_player_site_cast(
    context: Dict[str, Any],
    applied_ops: List[Dict[str, Any]],
) -> List[str]:
    """Keep traveling companions after the analyst batch.

    A missing location row does not drop someone who was already with the player.
    """
    if int(context.get("_ese_apply_depth") or 0) != 1:
        return []
    batch = context.pop("_player_site_travel_batch", None)
    if not isinstance(batch, dict):
        return []
    from engine.presence.occupancy import sync_cast_on_player_site_change

    return sync_cast_on_player_site_change(
        context,
        previous=str(batch.get("previous") or ""),
        new_label=str(batch.get("new") or context.get("scene") or ""),
        applied_ops=applied_ops,
        user_input=str(context.get("_turn_user_input") or ""),
    )


def _release_ese_apply_depth(context: Dict[str, Any], base_depth: int) -> None:
    context["_ese_apply_depth"] = base_depth
    if base_depth <= 0:
        context.pop("_ese_apply_depth", None)
        context.pop("_player_site_travel_batch", None)


def apply_ese_ops(
    changes: List[Dict[str, Any]],
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]] = None,
    *,
    session_id: Optional[int] = None,
    turn_number: Optional[int] = None,
    persist_changes: bool = True,
    char_entities: Optional[Dict[int, str]] = None,
    turn_witnesses: Optional[List[str]] = None,
    social_mode: bool = False,
    replay_mode: bool = False,
) -> Dict[str, Any]:
    """
    Apply validated analyst extractions to RAM, then persist in one SQLite transaction.

    When ``persist_changes`` and ``session_id`` are set, RAM apply runs on a copy.
    ``persist_applied_ese_ops`` is the only SQLite writer. Live context is published
    only after that transaction commits.
    """
    live_context = context
    use_copy = bool(persist_changes and session_id)
    if use_copy:
        context = _ese_work_context(live_context)
    base_depth = int(context.get("_ese_apply_depth") or 0)
    context["_ese_apply_depth"] = base_depth + 1
    try:
        return _apply_ese_ops_unlocked(
            changes,
            context,
            turn_events,
            session_id=session_id,
            turn_number=turn_number,
            persist_changes=persist_changes,
            char_entities=char_entities,
            turn_witnesses=turn_witnesses,
            social_mode=social_mode,
            replay_mode=replay_mode,
            live_context=live_context,
            use_copy=use_copy,
        )
    finally:
        _release_ese_apply_depth(context, base_depth)


def _apply_ese_ops_unlocked(
    changes: List[Dict[str, Any]],
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]] = None,
    *,
    session_id: Optional[int] = None,
    turn_number: Optional[int] = None,
    persist_changes: bool = True,
    char_entities: Optional[Dict[int, str]] = None,
    turn_witnesses: Optional[List[str]] = None,
    social_mode: bool = False,
    replay_mode: bool = False,
    live_context: Optional[Dict[str, Any]] = None,
    use_copy: bool = False,
) -> Dict[str, Any]:
    if live_context is None:
        live_context = context

    from engine.context import get_active_character

    turn_no = int(turn_number or context.get("turn_count") or 0)
    attr_batch: List[Dict[str, Any]] = []
    rel_batch: List[Dict[str, Any]] = []
    applied_ops: List[Dict[str, Any]] = []
    vitals_applied: Dict[str, Set[str]] = {}

    if turn_witnesses is not None:
        context["_turn_witnesses"] = list(turn_witnesses)

    for change in changes:
        if not change.get("committed"):
            continue
        op_type = str(change.get("type") or "").strip()

        if op_type == "vitals_delta":
            entity_name = change.get("entity")
            target_char = get_active_character(context, str(entity_name or ""))
            if not target_char:
                continue
            changed, kinds = apply_vitals_delta(
                target_char, change, context, turn_events=turn_events
            )
            if not changed:
                change["committed"] = False
                change["flag"] = "no_op"
                continue
            change["applied_kinds"] = sorted(kinds)
            applied_ops.append(change)
            key = str(target_char.get("name") or entity_name).strip().lower()
            vitals_applied.setdefault(key, set()).update(kinds)
            continue

        if op_type == "attribute":
            attribute = str(change.get("attribute") or change.get("key") or "").strip()
            from engine.story_objects import entity_belongs_to_session, is_story_object_attribute

            if is_story_object_attribute(attribute):
                eid = change.get("_entity_id") or change.get("entity_id")
                ensure_label = str(change.get("_ensure_card_label") or change.get("entity") or "").strip()
                if session_id and not context.get("memory_event_id"):
                    context["memory_event_id"] = int(session_id)
                if not eid and ensure_label:
                    from engine.story_objects import bare_mint_token, resolve_story_object_target

                    found, found_flag = resolve_story_object_target(ensure_label, context)
                    if found:
                        eid = found
                    elif found_flag == "other_session" or bare_mint_token(ensure_label):
                        ensure_label = ""
                if not eid and ensure_label and session_id:
                    from engine.story_objects import ensure_item_card

                    eid = ensure_item_card(
                        context,
                        slug=ensure_label,
                        label=ensure_label,
                        turn_number=turn_no,
                    )
                    if eid:
                        change["_entity_id"] = eid
                if not eid or not session_id or not entity_belongs_to_session(int(eid), int(session_id)):
                    change["committed"] = False
                    change["flag"] = "entity_not_in_session"
                    continue
                new_val = change.get("new_value")
                attr_batch.append(
                    {
                        "entity_id": eid,
                        "key": attribute,
                        "value": new_val,
                        "value_type": "text",
                        "confidence": float(change.get("confidence") or 1.0),
                        "source": "analyst",
                        "session_id": session_id,
                        "turn_number": turn_no,
                    }
                )
                change["_entity_id"] = eid
                applied_ops.append(change)
                continue
            if is_mood_attribute(attribute):
                change["committed"] = False
                change["flag"] = "mood_not_stored"
                continue
            if not is_allowed_analyst_attribute(attribute):
                continue
            if attribute.lower() in ("status.condition", "status.conditions"):
                known = _known_status_value(change.get("new_value"))
                if known is None:
                    change["committed"] = False
                    change["flag"] = "status_not_in_catalog"
                    continue
                change["new_value"] = known
            from engine.analyst.attributes import is_technique_unlock_key

            if is_technique_unlock_key(attribute):
                if not _apply_technique_unlock_attribute(change, attribute, context, turn_events):
                    change["committed"] = False
                    if not change.get("flag"):
                        change["flag"] = "technique_not_in_catalog"
                    continue
                if change.get("flag") in (
                    "technique_already_known",
                    "technique_base_loadout",
                    "technique_not_unlocked",
                ):
                    change["committed"] = False
                    continue
            if attribute == "location.current":
                from engine.session_locks import is_location_locked

                if is_location_locked(context):
                    change["committed"] = False
                    change["flag"] = "location_locked"
                    continue
                loc = str(change.get("new_value") or "").strip()
                if loc:
                    try:
                        from engine.location import register_session_location

                        node = register_session_location(context, loc)
                        if node and node.get("name"):
                            loc = str(node.get("name")).strip()
                            change["new_value"] = loc
                    except Exception:
                        pass
                    try:
                        from engine.dm_sandbox import maybe_mint_sandbox_location

                        maybe_mint_sandbox_location(context, loc)
                    except Exception:
                        pass
                # Session travel may be an unauthored diner/bathroom. Occupancy still
                # only matches the world catalog; HUD scene follows the player.
            if attribute.lower().startswith("inventory.") and not _apply_inventory_attribute(
                change, attribute, context, turn_events, turn_number=turn_no
            ):
                change["committed"] = False
                change.setdefault("flag", "item_not_in_catalog")
                continue
            eid = change.get("_entity_id") or change.get("entity_id")
            if not eid:
                entity_name = change.get("entity")
                eid = get_entity_id_by_name(str(entity_name or ""), world_id=world_id_from_context(context))
            if not eid:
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
            if attribute == "location.current" and isinstance(new_val, str) and new_val.strip():
                from engine.context import get_active_character
                from engine.location.resolve import scene_committed_this_turn
                from engine.presence.boundary import apply_player_location_follow

                who = get_active_character(context, str(change.get("entity") or ""))
                if isinstance(who, dict):
                    label = new_val.strip()
                    loc = who.get("location")
                    if isinstance(loc, dict):
                        loc["current"] = label
                    else:
                        who["location"] = {"current": label}
                if not scene_committed_this_turn(context):
                    apply_player_location_follow(
                        context, change.get("entity"), new_val.strip()
                    )
            change["_entity_id"] = eid
            applied_ops.append(change)
            continue

        if op_type == "relation":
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
                }
            )
            applied_ops.append(change)
            continue

        if op_type == "milestone":
            content = str(change.get("content") or "").strip()
            if not content:
                continue
            applied_ops.append(change)
            continue

        if op_type == "itinerary":
            from engine.session_itinerary import apply_itinerary_change

            if not apply_itinerary_change(context, change):
                change["committed"] = False
                if not change.get("flag"):
                    change["flag"] = "itinerary_rejected"
                continue
            applied_ops.append(change)
            continue

        if op_type == "complete_agenda":
            from engine.agenda_manager import preview_completable_agenda_goal
            from engine.memory.identity import resolve_memory_event_id

            eid = change.get("_entity_id") or change.get("entity_id")
            if not eid:
                entity_name = change.get("entity")
                eid = get_entity_id_by_name(
                    str(entity_name or ""), world_id=world_id_from_context(context)
                )
            agenda_key = str(change.get("agenda_key") or "").strip().lower()
            scoped_sid = session_id or resolve_memory_event_id(context)
            if not eid or not agenda_key or not scoped_sid:
                change["committed"] = False
                change["flag"] = "unknown_agenda_key"
                continue
            try:
                wid = world_id_from_context(context)
            except ValueError:
                wid = None
            goal = preview_completable_agenda_goal(
                int(scoped_sid),
                int(eid),
                agenda_key,
                world_id=wid,
            )
            if not goal:
                change["committed"] = False
                change["flag"] = "unknown_agenda_key"
                continue
            who = str(change.get("entity") or "").strip()
            evidence = str(change.get("evidence") or "").strip()
            milestone = f"{who} completed arc: {goal}" if who else f"agenda:{agenda_key}"
            if evidence:
                milestone = f"{milestone} — {evidence}"
            change["_milestone_content"] = milestone
            change["committed"] = True
            applied_ops.append(change)
            continue

        if op_type == "combat_state":
            new_active = bool(change.get("combat_active"))
            change["previous_combat_active"] = bool(context.get("combat_active"))
            context["combat_active"] = new_active
            applied_ops.append(change)
            continue

        if op_type == "spawn_entity":
            from engine.presence import add_entity_to_active_scene
            from engine.witness_utils import witnesses_from_context

            entity_ref = str(change.get("entity_id") or "").strip()
            ok, spawned_name = add_entity_to_active_scene(entity_ref, context)
            if not ok:
                change["committed"] = False
                change["flag"] = "already_in_scene" if spawned_name else "entity_not_found"
                continue
            change["spawned_name"] = spawned_name
            context["_turn_witnesses"] = witnesses_from_context(context)
            applied_ops.append(change)
            continue

        if op_type == "time_skip":
            from engine.chrono.commit import commit_time_skip_from_analyst
            from engine.session_locks import is_time_locked

            if is_time_locked(context):
                change["committed"] = False
                change["flag"] = "time_locked"
                continue
            info = commit_time_skip_from_analyst(context, change)
            if info:
                applied_ops.append(change)
            else:
                change["committed"] = False
                change["flag"] = (
                    "already_applied_inline"
                    if context.get("_explicit_time_skip_applied")
                    else "invalid_time_skip"
                )
            continue

        if op_type == "despawn_entity":
            from engine.presence import remove_entity_from_active_scene
            from engine.witness_utils import witnesses_from_context

            entity_ref = str(change.get("entity_id") or "").strip()
            ok, removed_name = remove_entity_from_active_scene(
                entity_ref, context, allow_player=False
            )
            if not ok:
                change["committed"] = False
                change["flag"] = "not_in_scene"
                continue
            change["despawned_name"] = removed_name
            context["_turn_witnesses"] = witnesses_from_context(context)
            applied_ops.append(change)
            continue

    combat_write = _derive_combat_active(applied_ops, context, social_mode=social_mode)
    if combat_write is not None:
        context["combat_active"] = bool(combat_write)

    ese_out = {
        "applied_ops": applied_ops,
        "vitals_applied": {k: sorted(v) for k, v in vitals_applied.items()},
        "attribute_count": len(attr_batch),
        "relation_count": len(rel_batch),
    }
    left = _finalize_player_site_cast(context, applied_ops)
    if left:
        ese_out["cast_left_behind"] = left

    if use_copy and (applied_ops or combat_write is not None):
        import engine.ese_apply as ese

        ese.persist_applied_ese_ops(
            ese_out,
            context,
            session_id=session_id,
            turn_number=turn_no,
            replay_mode=replay_mode,
            push_character_vitals=True,
        )
        _publish_ese_work(live_context, context)
    return ese_out

