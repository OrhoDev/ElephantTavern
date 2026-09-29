"""Pragmatic ESE dispatcher — unified post-turn state commit path."""

from __future__ import annotations

import copy
import json
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.analyst_attributes import (
    clamp_mood_transition,
    is_allowed_analyst_attribute,
    is_mood_attribute,
    normalize_mood_label,
)
from engine.memory_store import (
    bulk_set_attributes,
    bulk_set_relations,
    create_entity,
    get_entity_id_by_name,
    memory_transaction,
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


def _ese_work_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """Shallow-copy context with a private roster so persist failure cannot publish."""
    from engine.secrets import SECRET_DISCOVERIES_KEY

    work = dict(context)
    work["characters"] = copy.deepcopy(context.get("characters") or [])
    if SECRET_DISCOVERIES_KEY in context:
        work[SECRET_DISCOVERIES_KEY] = copy.deepcopy(context.get(SECRET_DISCOVERIES_KEY))
    if isinstance(context.get("session_items"), list):
        work["session_items"] = copy.deepcopy(context.get("session_items"))
    if isinstance(context.get("session_locations"), list):
        work["session_locations"] = copy.deepcopy(context.get("session_locations"))
    if isinstance(context.get("session_itinerary"), list):
        work["session_itinerary"] = copy.deepcopy(context.get("session_itinerary"))
    return work


def _publish_ese_work(live: Dict[str, Any], work: Dict[str, Any]) -> None:
    """Swap applied roster/scene/combat/chrono/witnesses onto live after SQLite commit."""
    from engine.roster_merge import merge_character_roster_from_snapshot

    from engine.secrets import SECRET_DISCOVERIES_KEY

    merge_character_roster_from_snapshot(live, work)
    if isinstance(work.get("chrono"), dict):
        live["chrono"] = copy.deepcopy(work.get("chrono"))
    if "_explicit_time_skip_applied" in work:
        live["_explicit_time_skip_applied"] = copy.deepcopy(work.get("_explicit_time_skip_applied"))
    if "combat_active" in work:
        live["combat_active"] = bool(work.get("combat_active"))
    if "_turn_witnesses" in work:
        live["_turn_witnesses"] = copy.deepcopy(work.get("_turn_witnesses"))
    if SECRET_DISCOVERIES_KEY in work:
        live[SECRET_DISCOVERIES_KEY] = copy.deepcopy(work.get(SECRET_DISCOVERIES_KEY))
    if isinstance(work.get("session_items"), list):
        live["session_items"] = copy.deepcopy(work.get("session_items"))
    if isinstance(work.get("session_locations"), list):
        live["session_locations"] = copy.deepcopy(work.get("session_locations"))
    if isinstance(work.get("session_itinerary"), list):
        live["session_itinerary"] = copy.deepcopy(work.get("session_itinerary"))


def _resolve_session_entity_id(
    context: Dict[str, Any],
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[int]:
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return None
    scene = str(context.get("scene") or "").strip()
    if scene:
        eid = get_entity_id_by_name(scene, world_id=world_id, conn=conn)
        if eid:
            return eid
        return create_entity(scene, "location", world_id=world_id, conn=conn)
    sm = context.get("state_manager")
    world_name = getattr(sm, "world_name", None) if sm is not None else None
    if world_name:
        eid = get_entity_id_by_name(str(world_name), world_id=world_id, conn=conn)
        if eid:
            return eid
    return None


def _write_combat_active_attr(
    context: Dict[str, Any],
    active: bool,
    *,
    session_id: Optional[int],
    turn_number: int,
    conn: Optional[sqlite3.Connection] = None,
) -> None:
    """Persist ``session.combat_active`` without assigning RAM combat state."""
    if not session_id:
        return
    entity_id = _resolve_session_entity_id(context, conn=conn)
    if not entity_id:
        return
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
        ],
        conn=conn,
    )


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
    *,
    turn_number: int = 0,
) -> bool:
    """Route an analyst ``inventory.<id>`` flag into the live inventory.

    Returns False when no catalog/session item matches and emergent mint is off.
    """
    from engine.context import get_active_character
    from engine.inventory import (
        add_item,
        item_qty,
        remove_item,
        resolve_catalog_item_key,
    )
    from engine.session_items import (
        effective_items_catalog,
        inventory_emergent_enabled,
        item_transfer_material_hint,
        register_session_item,
    )

    token = attribute.split(".", 1)[1].strip() if "." in attribute else ""
    if not token:
        return False

    catalog = effective_items_catalog(context)
    item_id = resolve_catalog_item_key(catalog, token)

    target = get_active_character(context, str(change.get("entity") or ""))
    if target:
        current = item_qty(target, item_id) if item_id else item_qty(target, token)
    else:
        current = 0

    wanted = _possession_target_qty(change.get("new_value"), current if item_id else 0)

    if not item_id:
        sm = context.get("state_manager")
        base = getattr(sm, "items_catalog", None) or {}
        if isinstance(base, dict) and resolve_catalog_item_key(base, token):
            item_id = resolve_catalog_item_key(base, token)
        elif wanted <= 0:
            return False
        elif not inventory_emergent_enabled(context):
            return False
        elif not item_transfer_material_hint(context):
            change["flag"] = "item_not_material"
            return False
        else:
            row = register_session_item(context, token, turn_number=turn_number)
            if not row:
                return False
            catalog = effective_items_catalog(context)
            item_id = str(row.get("id") or "")
            change["item_id"] = item_id
            change["session_minted"] = True
            if target:
                current = item_qty(target, item_id)
                wanted = _possession_target_qty(change.get("new_value"), current)
    else:
        change["item_id"] = item_id

    if not item_id:
        return False

    if not target:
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


def _resolve_catalog_technique_id(context: Dict[str, Any], token: str) -> Optional[str]:
    from engine.technique_mechanics import lookup_technique_entry

    sm = context.get("state_manager")
    catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
    entry = lookup_technique_entry(token, catalog if isinstance(catalog, dict) else None)
    if not entry:
        return None
    tid = str(entry.get("id") or token).strip()
    return tid or None


def _character_known_techniques(char: Dict[str, Any]) -> set:
    known = set()
    for t in char.get("base_techniques") or []:
        s = str(t or "").strip()
        if s:
            known.add(s.lower())
    st = char.get("state") or {}
    for t in st.get("unlocked_techniques") or []:
        s = str(t or "").strip()
        if s:
            known.add(s.lower())
    return known


def _character_base_techniques(char: Dict[str, Any]) -> set:
    out = set()
    for t in char.get("base_techniques") or []:
        s = str(t or "").strip().lower()
        if s:
            out.add(s)
    return out


def _technique_unlock_is_revoke(new_value: Any) -> bool:
    if new_value is None:
        return False
    if isinstance(new_value, bool):
        return not new_value
    if isinstance(new_value, (int, float)):
        return int(new_value) <= 0
    text = str(new_value or "").strip().lower()
    return text in ("false", "no", "none", "null", "gone", "lost", "dropped", "0", "")


def _apply_technique_unlock_attribute(
    change: Dict[str, Any],
    attribute: str,
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]],
) -> bool:
    from engine.analyst_attributes import is_technique_unlock_key
    from engine.context import get_active_character

    if not is_technique_unlock_key(attribute):
        return True

    systems = context.get("systems") or {}
    if not systems.get("techniques", True):
        change["flag"] = "techniques_disabled"
        return False

    parts = attribute.split(".")
    token = parts[1].strip() if len(parts) >= 2 else ""
    if not token:
        return False

    revoke = _technique_unlock_is_revoke(change.get("new_value"))
    if not revoke and not change.get("new_value") and change.get("new_value") is not False:
        return True

    tech_id = _resolve_catalog_technique_id(context, token)
    if not tech_id:
        return False

    target = get_active_character(context, str(change.get("entity") or ""))
    if not target:
        change["technique_id"] = tech_id
        return True

    from engine.catalog_patches import technique_label_for_prompt

    sm = context.get("state_manager")
    catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
    label = technique_label_for_prompt(tech_id, catalog if isinstance(catalog, dict) else None)
    who = str(target.get("name") or change.get("entity") or "Someone")
    st = target.setdefault("state", {})
    unlocked = [str(u).strip() for u in (st.get("unlocked_techniques") or []) if str(u).strip()]
    tech_low = tech_id.lower()
    base = _character_base_techniques(target)

    if revoke:
        in_unlocked = any(u.lower() == tech_low for u in unlocked)
        if in_unlocked:
            st["unlocked_techniques"] = [u for u in unlocked if u.lower() != tech_low]
            change["technique_id"] = tech_id
            if turn_events is not None:
                turn_events.append(
                    {"type": "system", "text": f"{who} no longer has {label} unlocked."}
                )
            return True
        if tech_low in base:
            change["flag"] = "technique_base_loadout"
            return True
        change["flag"] = "technique_not_unlocked"
        return True

    known = _character_known_techniques(target)
    if tech_low in known:
        change["flag"] = "technique_already_known"
        return True

    unlocked.append(tech_id)
    st["unlocked_techniques"] = unlocked
    change["technique_id"] = tech_id
    if turn_events is not None:
        turn_events.append({"type": "system", "text": f"{who} learned {label}."})
    return True


def _known_status_value(raw: Any) -> Optional[str]:
    """Keep catalogued/legacy status tokens; drop invented labels."""
    from engine.status_mechanics import status_is_known

    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    parts = [p.strip() for p in str(raw).split(",") if str(p).strip()]
    if not parts:
        return None
    known = [p for p in parts if status_is_known(p)]
    if not known:
        return None
    return ", ".join(known)


def _sync_scene_to_player_location(
    context: Dict[str, Any],
    entity_name: Any,
    new_location: str,
) -> None:
    """Follow the session player's move with the scene.

    Only the player drags the scene: an NPC walking out must not relocate it.
    Scene commit stamps the session player's ``location.current`` only;
    companions on the scene roster need analyst ``location.current`` or despawn.
    """
    name = str(entity_name or "").strip()
    if not name:
        return
    from engine.context import get_active_character
    from engine.context.runtime import is_session_player

    char = get_active_character(context, name)
    if not char or not is_session_player(char, context):
        return
    from engine.location_context import commit_scene_move, same_location_label

    if same_location_label(context.get("scene"), new_location):
        return
    info = commit_scene_move(context, new_location)
    if not info:
        return
    context["_scene_commit_source"] = "analyst"
    from engine.presence.travel import on_scene_committed

    on_scene_committed(
        context,
        previous=str(info.get("previous") or ""),
        source="analyst",
    )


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
            if not is_allowed_analyst_attribute(attribute):
                continue
            if attribute.lower() in ("status.condition", "status.conditions"):
                known = _known_status_value(change.get("new_value"))
                if known is None:
                    change["committed"] = False
                    change["flag"] = "status_not_in_catalog"
                    continue
                change["new_value"] = known
            if is_mood_attribute(attribute):
                from engine.context.runtime import is_session_player

                target = get_active_character(context, str(change.get("entity") or ""))
                if target and is_session_player(target, context):
                    change["committed"] = False
                    change["flag"] = "player_mood_owned"
                    continue
                db_old = change.get("_db_old_value")
                if db_old is None:
                    db_old = change.get("old_value")
                clamped, clamp_flag = clamp_mood_transition(
                    change.get("new_value"),
                    db_old,
                )
                change["new_value"] = clamped
                if clamp_flag:
                    change["intensity_clamp"] = clamp_flag
                canon_new, _, _ = normalize_mood_label(clamped)
                canon_db, _, _ = normalize_mood_label(db_old)
                if canon_new and canon_db and canon_new == canon_db:
                    change["committed"] = False
                    change["flag"] = "mood_unchanged"
                    continue
            from engine.analyst_attributes import is_technique_unlock_key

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
                        from engine.location_context import register_session_location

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
                _sync_scene_to_player_location(context, change.get("entity"), new_val.strip())
            if attribute.lower().startswith("knowledge."):
                from engine.secrets import record_knowledge_discovery

                record_knowledge_discovery(context, attribute, change.get("entity"))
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
            applied_ops.append(change)
            continue

        if op_type == "time_skip":
            from engine.analyst import commit_time_skip
            from engine.session_locks import is_time_locked

            if is_time_locked(context):
                change["committed"] = False
                change["flag"] = "time_locked"
                continue
            info = commit_time_skip(
                context,
                change.get("minutes_passed") or 0,
                weekday=change.get("weekday"),
                target_clock_minutes=change.get("target_clock_minutes"),
                label=str(change.get("label") or ""),
                source=str(change.get("source") or "ese"),
                tier=change.get("tier") or "B",
                elapsed=change.get("elapsed"),
            )
            if info:
                applied_ops.append(change)
            else:
                change["committed"] = False
                try:
                    mins = int(change.get("minutes_passed") or 0)
                except (TypeError, ValueError):
                    mins = 0
                change["flag"] = "already_applied_inline" if mins > 0 else "invalid_time_skip"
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

    if use_copy and (applied_ops or combat_write is not None):
        persist_applied_ese_ops(
            ese_out,
            context,
            session_id=session_id,
            turn_number=turn_no,
            replay_mode=replay_mode,
            push_character_vitals=True,
        )
        _publish_ese_work(live_context, context)
    return ese_out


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
    from engine.context import get_active_character
    from engine.memory_store import push_state_to_db

    if not session_id:
        return
    applied = [op for op in (ese_out.get("applied_ops") or []) if isinstance(op, dict)]
    chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    if not applied and not (push_character_vitals and chars):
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
                        "source": "analyst",
                        "session_id": session_id,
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

    if conn is not None:
        # Caller still holds the write transaction; embedding now would outlive a rollback.
        _write(conn)
        return
    with memory_transaction() as txn:
        _write(txn)
    if pending_embeds:
        import threading
        from engine.memory.retrieval import _embed_and_store_event

        sm_cfg = getattr(context.get("state_manager"), "config", None)
        for event_id, content in pending_embeds:
            threading.Thread(
                target=_embed_and_store_event,
                args=(event_id, content, sm_cfg),
                daemon=True,
            ).start()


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
