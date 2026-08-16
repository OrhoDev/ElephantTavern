"""Pragmatic ESE dispatcher — unified post-turn state commit path."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.analyst_attributes import is_allowed_analyst_attribute
from engine.memory_store import (
    bulk_set_attributes,
    bulk_set_relations,
    create_entity,
    get_entity_id_by_name,
    log_event,
    world_id_from_context,
)
from engine.vitals_apply import apply_vitals_delta, severity_to_hp_delta, should_skip_ghost_command

_COMBAT_MILESTONE_HINTS = (
    "fight",
    "battle",
    "combat",
    "attack",
    "defeated",
    "struck",
    "wounded",
    "killed",
)

_HOSTILE_VALENCES = frozenset({"negative", "hostile"})
_HOSTILE_PREDICATE_FRAGMENTS = (
    "hostile",
    "enemy",
    "hates",
    "attacking",
    "threatens",
)


def _norm_condition(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    if not s or s.lower() in ("none", "null", ""):
        return None
    return s


def _is_hostile_relation(change: Dict[str, Any]) -> bool:
    valence = str(change.get("valence") or "").strip().lower()
    if valence in _HOSTILE_VALENCES:
        return True
    pred = str(change.get("predicate") or "").strip().lower()
    return any(frag in pred for frag in _HOSTILE_PREDICATE_FRAGMENTS)


def _is_combat_milestone(content: str) -> bool:
    low = str(content or "").strip().lower()
    if not low:
        return False
    return any(hint in low for hint in _COMBAT_MILESTONE_HINTS)


def _vitals_signals_combat(change: Dict[str, Any], context: Dict[str, Any]) -> bool:
    from engine.context import get_active_character

    entity_name = change.get("entity")
    target = get_active_character(context, str(entity_name or ""))
    if not target:
        return False
    severity = str(change.get("impact_severity") or "none").strip().lower()
    if severity not in ("none", ""):
        hp_delta = severity_to_hp_delta(severity, target, context)
        if hp_delta != 0:
            return True
    try:
        ce_delta = int(change.get("ce_delta") or 0)
    except (TypeError, ValueError):
        ce_delta = 0
    if ce_delta != 0:
        return True
    if _norm_condition(change.get("condition_applied")):
        return True
    return False


def _resolve_session_entity_id(context: Dict[str, Any]) -> Optional[int]:
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return None
    scene = str(context.get("scene") or "").strip()
    if scene:
        eid = get_entity_id_by_name(scene, world_id=world_id)
        if eid:
            return eid
        return create_entity(scene, "location", world_id=world_id)
    sm = context.get("state_manager")
    world_name = getattr(sm, "world_name", None) if sm is not None else None
    if world_name:
        eid = get_entity_id_by_name(str(world_name), world_id=world_id)
        if eid:
            return eid
    return None


def _persist_combat_active(
    context: Dict[str, Any],
    active: bool,
    *,
    session_id: Optional[int],
    turn_number: int,
    persist_changes: bool,
) -> bool:
    prev = bool(context.get("combat_active"))
    context["combat_active"] = bool(active)
    if not persist_changes or not session_id:
        return prev != bool(active)
    entity_id = _resolve_session_entity_id(context)
    if not entity_id:
        return prev != bool(active)
    bulk_set_attributes(
        [
            {
                "entity_id": entity_id,
                "key": "session.combat_active",
                "value": bool(active),
                "value_type": "bool",
                "confidence": 1.0,
                "source": "ese",
                "session_id": session_id,
                "turn_number": turn_number,
            }
        ]
    )
    return prev != bool(active)


def _derive_combat_active(
    applied_ops: List[Dict[str, Any]],
    context: Dict[str, Any],
    *,
    social_mode: bool,
) -> Optional[bool]:
    """Return explicit combat_active write, or None to leave unchanged."""
    explicit: Optional[bool] = None
    combat_signal = False
    hostile_relation = False

    for op in applied_ops:
        op_type = op.get("type")
        if op_type == "combat_state":
            explicit = bool(op.get("combat_active"))
        elif op_type == "vitals_delta" and _vitals_signals_combat(op, context):
            combat_signal = True
        elif op_type == "milestone" and _is_combat_milestone(str(op.get("content") or "")):
            combat_signal = True
        elif op_type == "relation" and _is_hostile_relation(op):
            hostile_relation = True

    if explicit is not None:
        return explicit
    if combat_signal:
        return True
    if social_mode and not hostile_relation:
        return False
    return None


def _possession_target_qty(new_value: Any, current_qty: int) -> int:
    """Units the character should hold after an ``inventory.<id>`` flag change."""
    if isinstance(new_value, bool):
        return max(current_qty, 1) if new_value else 0
    if isinstance(new_value, (int, float)):
        return max(0, int(new_value))
    text = str(new_value or "").strip().lower()
    if text in ("false", "no", "none", "null", "gone", "lost", "dropped", "0", ""):
        return 0
    try:
        return max(0, int(float(text)))
    except ValueError:
        return max(current_qty, 1)


def _apply_inventory_attribute(
    change: Dict[str, Any],
    attribute: str,
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]],
) -> bool:
    """Route an analyst ``inventory.<id>`` flag into the live inventory.

    Returns False when no authored catalog item matches, so the caller can drop
    the change instead of recording possession of an item that does not exist.
    """
    from engine.context import get_active_character
    from engine.inventory import (
        add_item,
        item_qty,
        remove_item,
        resolve_catalog_item_key,
    )

    token = attribute.split(".", 1)[1].strip() if "." in attribute else ""
    if not token:
        return False

    sm = context.get("state_manager")
    catalog = getattr(sm, "items_catalog", None) or {}
    if not catalog:
        # Nothing authored to check against, so authorship cannot be enforced:
        # keep the durable possession flag but never fabricate a live stack.
        return True
    item_id = resolve_catalog_item_key(catalog, token)
    if not item_id:
        return False
    change["item_id"] = item_id

    target = get_active_character(context, str(change.get("entity") or ""))
    if not target:
        # Off-scene character: keep the durable possession flag, no live stack.
        return True

    current = item_qty(target, item_id)
    wanted = _possession_target_qty(change.get("new_value"), current)
    if wanted == current:
        return True

    entry = catalog.get(item_id) if isinstance(catalog, dict) else None
    label = str((entry or {}).get("name") or item_id)
    who = str(target.get("name") or change.get("entity") or "Someone")

    if wanted > current:
        add_item(target, {"id": item_id, "qty": wanted - current}, catalog=catalog)
        text = f"{who} obtained {label}."
    else:
        remove_item(target, item_id, current - wanted)
        text = f"{who} no longer carries {label}."
    if turn_events is not None:
        turn_events.append({"type": "system", "text": text})
    return True


def _sync_scene_to_player_location(
    context: Dict[str, Any],
    entity_name: Any,
    new_location: str,
) -> None:
    """Follow the session player's move with ``context['scene']``.

    Only the player drags the scene: an NPC walking out must not relocate it.
    """
    name = str(entity_name or "").strip()
    if not name:
        return
    from engine.context import get_active_character
    from engine.context.runtime import is_session_player

    char = get_active_character(context, name)
    if not char or not is_session_player(char, context):
        return
    if str(context.get("scene") or "").strip().lower() == new_location.lower():
        return
    context["scene"] = new_location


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
    Master state-writing transaction for validated analyst extractions.
    Routes each committed change to the appropriate handler and logs applied ops.
    """
    from engine.context import get_active_character

    turn_no = int(turn_number or context.get("turn_count") or 0)
    attr_batch: List[Dict[str, Any]] = []
    rel_batch: List[Dict[str, Any]] = []
    applied_ops: List[Dict[str, Any]] = []
    vitals_applied: Dict[str, Set[str]] = {}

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
            if not is_allowed_analyst_attribute(attribute):
                continue
            if attribute.lower().startswith("inventory.") and not _apply_inventory_attribute(
                change, attribute, context, turn_events
            ):
                change["committed"] = False
                change["flag"] = "item_not_in_catalog"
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
                _sync_scene_to_player_location(context, change.get("entity"), new_val.strip())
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
            if persist_changes and session_id:
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="milestone",
                    content=content,
                    is_milestone=True,
                    witnesses=turn_witnesses,
                )
            applied_ops.append(change)
            continue

        if op_type == "combat_state":
            new_active = bool(change.get("combat_active"))
            change["previous_combat_active"] = bool(context.get("combat_active"))
            context["combat_active"] = new_active
            if persist_changes and session_id:
                evidence = str(change.get("evidence") or "").strip()
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="combat_state",
                    content=f"combat_active={new_active}"
                    + (f" — {evidence}" if evidence else ""),
                    witnesses=turn_witnesses,
                )
            applied_ops.append(change)
            continue

        if op_type == "spawn_entity":
            from engine.scene_roster import add_entity_to_active_scene
            from engine.witness_utils import witnesses_from_context

            entity_ref = str(change.get("entity_id") or "").strip()
            ok, spawned_name = add_entity_to_active_scene(entity_ref, context)
            if not ok:
                change["committed"] = False
                change["flag"] = "already_in_scene" if spawned_name else "entity_not_found"
                continue
            change["spawned_name"] = spawned_name
            context["_turn_witnesses"] = witnesses_from_context(context)
            if persist_changes and session_id:
                spawned_char = get_active_character(context, spawned_name or entity_ref)
                if spawned_char:
                    from engine.memory_store import push_state_to_db

                    push_state_to_db(
                        spawned_char,
                        session_id=session_id,
                        turn_number=turn_no,
                        world_id=world_id_from_context(context),
                    )
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="spawn_entity",
                    content=f"Spawned {spawned_name or entity_ref} into scene.",
                    witnesses=context.get("_turn_witnesses"),
                )
            applied_ops.append(change)
            continue

        if op_type == "despawn_entity":
            from engine.scene_roster import remove_entity_from_active_scene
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
            if persist_changes and session_id:
                log_event(
                    session_id=session_id,
                    turn_number=turn_no,
                    event_type="despawn_entity",
                    content=f"Removed {removed_name or entity_ref} from scene.",
                    witnesses=context.get("_turn_witnesses"),
                )
            applied_ops.append(change)
            continue

    if attr_batch or rel_batch:
        if persist_changes:
            if attr_batch:
                bulk_set_attributes(attr_batch)
            if rel_batch:
                bulk_set_relations(rel_batch)

    combat_write = _derive_combat_active(applied_ops, context, social_mode=social_mode)
    if combat_write is not None:
        _persist_combat_active(
            context,
            combat_write,
            session_id=session_id,
            turn_number=turn_no,
            persist_changes=persist_changes,
        )

    if persist_changes and session_id and applied_ops and not replay_mode:
        log_event(
            session_id=session_id,
            turn_number=turn_no,
            event_type="ese_ledger",
            content=f"Applied {len(applied_ops)} ESE operation(s).",
            extractions={"ese_ops": applied_ops},
            witnesses=turn_witnesses,
        )

    return {
        "applied_ops": applied_ops,
        "vitals_applied": {k: sorted(v) for k, v in vitals_applied.items()},
        "attribute_count": len(attr_batch),
        "relation_count": len(rel_batch),
    }


def apply_ghost_commands_after_analyst(
    commands: List[str],
    context: Dict[str, Any],
    vitals_applied: Dict[str, Set[str]],
    *,
    turn_events: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[str], Dict[str, Set[str]]]:
    """Run ghost SYS_COMMAND fallbacks after analyst, deduping vitals classes."""
    from engine.chat import handle_command

    merged: Dict[str, Set[str]] = {
        str(k).strip().lower(): set(v) for k, v in (vitals_applied or {}).items()
    }
    applied: List[str] = []
    for cmd in commands or []:
        if should_skip_ghost_command(cmd, merged):
            continue
        handle_command(cmd, context, turn_events)
        applied.append(cmd)
    return applied, merged
