"""Per op-type apply handlers registered on ``apply.APPLY_REGISTRY``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

from engine.analyst.attributes import (
    is_allowed_analyst_attribute,
    is_mood_attribute,
)
from engine.analyst.op_dispatch import (
    OP_ATTRIBUTE,
    OP_COMBAT_STATE,
    OP_COMPLETE_AGENDA,
    OP_DESPAWN_ENTITY,
    OP_ITINERARY,
    OP_LORE_INVALIDATE,
    OP_MILESTONE,
    OP_RELATION,
    OP_SECRET_DISCOVER,
    OP_SECRET_INVENT,
    OP_SPAWN_ENTITY,
    OP_STORYLINE,
    OP_TIME_SKIP,
    OP_VITALS_DELTA,
    OpRegistry,
)
from engine.ese.attributes import (
    _apply_inventory_attribute,
    _apply_technique_unlock_attribute,
    _known_status_value,
)
from engine.memory_store import get_entity_id_by_name, world_id_from_context
from engine.vitals_apply import apply_vitals_delta


@dataclass
class ApplyCtx:
    change: Dict[str, Any]
    context: Dict[str, Any]
    turn_events: Optional[List[Dict[str, Any]]]
    session_id: Optional[int]
    turn_no: int
    attr_batch: List[Dict[str, Any]]
    rel_batch: List[Dict[str, Any]]
    applied_ops: List[Dict[str, Any]]
    vitals_applied: Dict[str, Set[str]]
    replay: bool = False


def _analyst_complete_agenda_allowlist(
    context: Dict[str, Any],
    session_id: int,
) -> Optional[Set[Any]]:
    """Scene cast plus this turn's witnesses.

    That is the pair set ``complete_agenda_allowlist`` produces for the
    analyst pipeline. God and slash agenda resolve go through
    ``god_mode._apply_agenda`` and never reach this handler.
    """
    from engine.agenda_manager import complete_agenda_allowlist

    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return None
    names: List[str] = []
    for char in context.get("characters") or []:
        if isinstance(char, dict):
            name = str(char.get("name") or "").strip()
        else:
            name = str(char or "").strip()
        if name:
            names.append(name)
    for witness in context.get("_turn_witnesses") or []:
        token = str(witness or "").strip()
        if token:
            names.append(token)
    return complete_agenda_allowlist(int(session_id), world_id, names)


def register_apply_handlers(registry: OpRegistry[Any]) -> None:
    @registry.register(OP_VITALS_DELTA)
    def _apply_vitals_delta(ctx: ApplyCtx) -> None:
        from engine.context import get_active_character

        change = ctx.change
        context = ctx.context
        turn_events = ctx.turn_events
        applied_ops = ctx.applied_ops
        vitals_applied = ctx.vitals_applied

        entity_name = change.get("entity")
        target_char = get_active_character(context, str(entity_name or ""))
        if not target_char:
            return
        changed, kinds = apply_vitals_delta(
            target_char, change, context, turn_events=turn_events, replay=ctx.replay
        )
        if not changed:
            change["committed"] = False
            change["flag"] = "no_op"
            return
        change["applied_kinds"] = sorted(kinds)
        applied_ops.append(change)
        key = str(target_char.get("name") or entity_name).strip().lower()
        vitals_applied.setdefault(key, set()).update(kinds)

    @registry.register(OP_ATTRIBUTE)
    def _apply_attribute(ctx: ApplyCtx) -> None:
        from engine.context import get_active_character
        from engine.location.resolve import scene_committed_this_turn
        from engine.presence.boundary import apply_player_location_follow

        change = ctx.change
        context = ctx.context
        turn_events = ctx.turn_events
        session_id = ctx.session_id
        turn_no = ctx.turn_no
        attr_batch = ctx.attr_batch
        applied_ops = ctx.applied_ops

        attribute = str(change.get("attribute") or change.get("key") or "").strip()
        from engine.memory.entity_aliases import (
            alias_value_flag,
            is_alias_attribute,
            named_entity_alias_host,
            resolve_alias_host,
        )
        from engine.story_objects import entity_belongs_to_session, is_story_object_attribute

        if is_alias_attribute(attribute):
            host = None
            eid = change.get("_entity_id") or change.get("entity_id")
            if eid:
                host = named_entity_alias_host(int(eid), context)
            if not host:
                host = resolve_alias_host(str(change.get("entity") or ""), context)
            if host:
                flag = alias_value_flag(
                    change.get("new_value"), context, host["name"]
                )
                if flag or not session_id:
                    change["committed"] = False
                    change["flag"] = flag or "entity_not_in_session"
                    return
                attr_batch.append(
                    {
                        "entity_id": host["entity_id"],
                        "key": attribute,
                        "value": change.get("new_value"),
                        "value_type": "text",
                        "confidence": float(change.get("confidence") or 1.0),
                        "source": "analyst",
                        "session_id": session_id,
                        "turn_number": turn_no,
                    }
                )
                change["_entity_id"] = host["entity_id"]
                applied_ops.append(change)
                return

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
                return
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
            return
        if is_mood_attribute(attribute):
            change["committed"] = False
            change["flag"] = "mood_not_stored"
            return
        if not is_allowed_analyst_attribute(attribute):
            return
        if attribute.lower() in ("status.condition", "status.conditions"):
            known = _known_status_value(change.get("new_value"))
            if known is None:
                change["committed"] = False
                change["flag"] = "status_not_in_catalog"
                return
            change["new_value"] = known
        from engine.analyst.attributes import is_technique_unlock_key

        if is_technique_unlock_key(attribute):
            if not _apply_technique_unlock_attribute(change, attribute, context, turn_events):
                change["committed"] = False
                if not change.get("flag"):
                    change["flag"] = "technique_not_in_catalog"
                return
            if change.get("flag") in (
                "technique_already_known",
                "technique_base_loadout",
                "technique_not_unlocked",
            ):
                change["committed"] = False
                return
        if attribute == "location.current":
            from engine.session_locks import is_location_locked

            if is_location_locked(context):
                change["committed"] = False
                change["flag"] = "location_locked"
                return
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
        if attribute.lower().startswith("resources."):
            from engine.resource_bars import apply_resource_attribute

            if not apply_resource_attribute(change, attribute, context):
                change["committed"] = False
                change.setdefault("flag", "resource_not_attached")
                return
        if attribute.lower().startswith("inventory.") and not _apply_inventory_attribute(
            change, attribute, context, turn_events, turn_number=turn_no
        ):
            change["committed"] = False
            change.setdefault("flag", "item_not_in_catalog")
            return
        eid = change.get("_entity_id") or change.get("entity_id")
        if not eid:
            entity_name = change.get("entity")
            eid = get_entity_id_by_name(str(entity_name or ""), world_id=world_id_from_context(context))
        if not eid:
            return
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
        if str(attribute).strip().lower() == "knowledge.job" and session_id:
            from engine.memory.entity_aliases import job_alias_spec

            spec = job_alias_spec(
                context,
                str(change.get("entity") or ""),
                new_val,
                entity_id=int(eid),
                session_id=int(session_id),
                turn_number=turn_no,
                source="analyst",
            )
            if spec and not any(
                int(row.get("entity_id") or 0) == int(spec["entity_id"])
                and str(row.get("key") or "") == spec["key"]
                for row in attr_batch
            ):
                attr_batch.append(spec)
        if attribute == "location.current" and isinstance(new_val, str) and new_val.strip():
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

    @registry.register(OP_RELATION)
    def _apply_relation(ctx: ApplyCtx) -> None:
        change = ctx.change
        session_id = ctx.session_id
        turn_no = ctx.turn_no
        rel_batch = ctx.rel_batch
        applied_ops = ctx.applied_ops

        subj_id = change.get("_subject_id")
        obj_id = change.get("_object_id")
        predicate = change.get("predicate")
        if not subj_id or not obj_id or not predicate:
            return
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
        applied_ops.append(change)

    @registry.register(OP_MILESTONE)
    def _apply_milestone(ctx: ApplyCtx) -> None:
        change = ctx.change
        applied_ops = ctx.applied_ops
        content = str(change.get("content") or "").strip()
        if not content:
            return
        applied_ops.append(change)

    @registry.register(OP_ITINERARY)
    def _apply_itinerary(ctx: ApplyCtx) -> None:
        from engine.session_itinerary import apply_itinerary_change

        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        if not apply_itinerary_change(context, change):
            change["committed"] = False
            if not change.get("flag"):
                change["flag"] = "itinerary_rejected"
            return
        applied_ops.append(change)

    @registry.register(OP_COMPLETE_AGENDA)
    def _apply_complete_agenda(ctx: ApplyCtx) -> None:
        from engine.agenda_manager import preview_completable_agenda_goal
        from engine.memory.identity import resolve_memory_event_id

        change = ctx.change
        context = ctx.context
        session_id = ctx.session_id
        applied_ops = ctx.applied_ops

        eid = change.get("_entity_id") or change.get("entity_id")
        if not eid:
            entity_name = change.get("entity")
            eid = get_entity_id_by_name(
                str(entity_name or ""), world_id=world_id_from_context(context)
            )
        agenda_key = str(change.get("agenda_key") or "").strip().lower()
        scoped_sid = session_id or resolve_memory_event_id(context)
        who = str(change.get("entity") or "").strip()
        if not eid or not agenda_key or not scoped_sid or not who:
            change["committed"] = False
            change["flag"] = "unknown_agenda_key"
            return
        allow = context.get("_complete_agenda_allowlist")
        if not isinstance(allow, (set, frozenset)):
            allow = _analyst_complete_agenda_allowlist(context, int(scoped_sid))
        if allow is None or (who.lower(), agenda_key) not in allow:
            change["committed"] = False
            change["flag"] = "unknown_agenda_key"
            return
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
            return
        evidence = str(change.get("evidence") or "").strip()
        milestone = f"{who} completed arc: {goal}" if who else f"agenda:{agenda_key}"
        if evidence:
            milestone = f"{milestone} — {evidence}"
        change["_milestone_content"] = milestone
        change["committed"] = True
        applied_ops.append(change)

    @registry.register(OP_STORYLINE)
    def _apply_storyline(ctx: ApplyCtx) -> None:
        from engine.goal_moves import story_minutes

        # The clock is part of the row, so writing this take's ledger again gives the same row.
        ctx.change.setdefault("clock", story_minutes(ctx.context))
        ctx.applied_ops.append(ctx.change)

    @registry.register(OP_COMBAT_STATE)
    def _apply_combat_state(ctx: ApplyCtx) -> None:
        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        new_active = bool(change.get("combat_active"))
        change["previous_combat_active"] = bool(context.get("combat_active"))
        context["combat_active"] = new_active
        applied_ops.append(change)

    @registry.register(OP_SPAWN_ENTITY)
    def _apply_spawn_entity(ctx: ApplyCtx) -> None:
        from engine.presence import add_entity_to_active_scene
        from engine.witness_utils import live_roster_witnesses

        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        entity_ref = str(change.get("entity_id") or "").strip()
        origin = str(change.get("presence_origin") or "spawn").strip() or "spawn"
        ok, spawned_name = add_entity_to_active_scene(
            entity_ref, context, origin=origin, raise_dead=change.get("raise_dead") is True
        )
        if not ok:
            change["committed"] = False
            change["flag"] = "already_in_scene" if spawned_name else "entity_not_found"
            return
        change["spawned_name"] = spawned_name
        context["_turn_witnesses"] = live_roster_witnesses(context)
        applied_ops.append(change)

    @registry.register(OP_TIME_SKIP)
    def _apply_time_skip(ctx: ApplyCtx) -> None:
        from engine.chrono.commit import commit_time_skip_from_analyst
        from engine.session_locks import is_time_locked

        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        if is_time_locked(context):
            change["committed"] = False
            change["flag"] = "time_locked"
            return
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

    @registry.register(OP_DESPAWN_ENTITY)
    def _apply_despawn_entity(ctx: ApplyCtx) -> None:
        from engine.presence import remove_entity_from_active_scene
        from engine.witness_utils import live_roster_witnesses

        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        entity_ref = str(change.get("entity_id") or "").strip()
        ok, removed_name = remove_entity_from_active_scene(
            entity_ref, context, allow_player=False
        )
        if not ok:
            change["committed"] = False
            change["flag"] = "not_in_scene"
            return
        change["despawned_name"] = removed_name
        context["_turn_witnesses"] = live_roster_witnesses(context)
        applied_ops.append(change)

    @registry.register(OP_SECRET_DISCOVER)
    def _apply_secret_discover(ctx: ApplyCtx) -> None:
        from engine.secrets import discoveries_from_context, record_discovery

        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        canon_sid = str(change.get("secret_id") or "").strip()
        entity_name = str(change.get("entity") or "").strip()
        if not canon_sid or not entity_name:
            change["committed"] = False
            change["flag"] = "unknown_secret_id"
            return
        recorded = record_discovery(context, canon_sid, entity_name)
        if not recorded:
            token = entity_name.lower()
            have = [
                str(name).strip().lower()
                for name in (discoveries_from_context(context).get(canon_sid) or [])
            ]
            if token not in have:
                change["committed"] = False
                change["flag"] = "unknown_secret_id"
                return
        change["committed"] = True
        applied_ops.append(change)

    @registry.register(OP_SECRET_INVENT)
    def _apply_secret_invent(ctx: ApplyCtx) -> None:
        from engine.secrets import scrub_invented_secret_extraction, store_invented_secret

        change = ctx.change
        applied_ops = ctx.applied_ops
        try:
            result = store_invented_secret(
                ctx.context,
                body=change.get("body"),
                about=change.get("about"),
                audiences=change.get("audiences"),
            )
            if not result.get("ok"):
                change["committed"] = False
                change["flag"] = str(result.get("flag") or "rejected")
                return
            change["secret_id"] = str(result.get("id") or "")
            change["committed"] = True
            applied_ops.append(change)
        finally:
            scrub_invented_secret_extraction(change)

    @registry.register(OP_LORE_INVALIDATE)
    def _apply_lore_invalidate(ctx: ApplyCtx) -> None:
        from engine.nce.session_overrides import apply_lore_mutes

        change = ctx.change
        context = ctx.context
        applied_ops = ctx.applied_ops
        entry_ids = [
            str(raw).strip()
            for raw in (change.get("muted_entry_ids") or change.get("entry_ids") or [])
            if str(raw).strip()
        ]
        if not entry_ids:
            change["committed"] = False
            change["flag"] = "no_matching_lore"
            return
        reason = str(change.get("reason") or change.get("content") or "").strip()
        mentions = change.get("mentions") or []
        if not reason and mentions:
            reason = "; ".join(str(item) for item in mentions if str(item).strip())
        applied = apply_lore_mutes(
            context,
            entry_ids,
            int(ctx.turn_no or 0),
            reason=reason or OP_LORE_INVALIDATE,
            source="analyst",
        )
        if not applied:
            change["committed"] = False
            change["flag"] = "no_matching_lore"
            return
        change["muted_entry_ids"] = applied
        change["committed"] = True
        # The mute lives on the context and in this applied op. persist.py does
        # not yet write a lore_invalidate milestone row for the op.
        applied_ops.append(change)