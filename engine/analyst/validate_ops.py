"""Per op-type validate handlers for the analyst commit phase."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set

from engine.analyst.attributes import (
    inventory_precondition_conflict,
    is_allowed_analyst_attribute,
    is_location_value_sane,
    prepare_mood_attribute_extraction,
    snap_inventory_key,
)
from engine.analyst.extract import get_confidence_tier, resolve_entity
from engine.analyst.op_dispatch import (
    DEFAULT_OP_TYPE,
    OP_ATTRIBUTE,
    OP_COMBAT_STATE,
    OP_COMPLETE_AGENDA,
    OP_DESPAWN_ENTITY,
    OP_ITINERARY,
    OP_LORE_INVALIDATE,
    OP_MILESTONE,
    OP_RELATION,
    OP_SECRET_DISCOVER,
    OP_SPAWN_ENTITY,
    OP_TIME_SKIP,
    OP_VITALS_DELTA,
    OpRegistry,
)
from engine.analyst.time_skip import (
    _explicit_time_skip_already_applied,
    time_skip_op_matches_applied,
)
from engine.analyst.validate import (
    _attribute_is_restated,
    _firewall_blocks,
    _firewall_blocks_extra_character,
    _location_extract_is_interior,
    _location_extract_ungrounded,
    _relation_is_restated,
    _spawn_is_scheduled,
    milestone_is_trivial_scene_beat,
)
from engine.memory_store import get_entity_id_by_name, log_event

VALIDATE_REGISTRY = OpRegistry[Callable[["ValidateCtx"], None]](name="validate")


@dataclass
class ValidateCtx:
    ext: Dict[str, Any]
    idx: int
    results: List[Dict[str, Any]]
    context: Dict[str, Any]
    persist_changes: bool
    dm_firewall: Any
    world_id: str
    agenda_allowlist: Set[Any]
    char_entities: Dict[int, str]
    session_id: Optional[int]
    turn_number: Optional[int]
    turn_witnesses: Optional[List[str]]
    validation_status_for: Callable[[int, Dict[str, Any]], str]
    message: str
    target_entities: Dict[int, str]
    db_state: Dict[str, Any]
    place_names: Set[str]
    resolve_offcast_arrival_location: Callable[..., Optional[int]]


def _confidence(ctx: ValidateCtx) -> float:
    return float(ctx.ext.get("confidence", 1.0))


def _sandbox_if_needed(ctx: ValidateCtx) -> None:
    if not ctx.persist_changes:
        ctx.ext["flag"] = "sandbox_only"


@VALIDATE_REGISTRY.register(OP_COMBAT_STATE)
def _validate_combat_state(ctx: ValidateCtx) -> None:
    ext = ctx.ext
    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_SPAWN_ENTITY)
def _validate_spawn_entity(ctx: ValidateCtx) -> None:
    from engine.presence import is_entity_in_active_scene, resolve_world_entity_key

    ext = ctx.ext
    entity_ref = str(ext.get("entity_id") or "").strip()
    if not entity_ref:
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    world_key = resolve_world_entity_key(entity_ref, ctx.context)
    if not world_key:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_world"
        ctx.results.append(ext)
        return
    sm_char = ctx.context.get("state_manager")
    display = entity_ref
    if sm_char is not None:
        data = sm_char.get_character(world_key)
        if isinstance(data, dict):
            display = str(data.get("name") or world_key)
    if ctx.dm_firewall is not None and _firewall_blocks(display, ctx.dm_firewall):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return
    if is_entity_in_active_scene(world_key, ctx.context):
        ext["committed"] = False
        ext["flag"] = "already_in_scene"
        ctx.results.append(ext)
        return
    if not _spawn_is_scheduled(world_key, display, ctx.context):
        ext["committed"] = False
        ext["flag"] = "spawn_not_scheduled"
        ctx.results.append(ext)
        return
    ext["entity_id"] = world_key
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_DESPAWN_ENTITY)
def _validate_despawn_entity(ctx: ValidateCtx) -> None:
    from engine.context import get_active_character, is_session_player
    from engine.presence import resolve_world_entity_key

    ext = ctx.ext
    entity_ref = str(ext.get("entity_id") or "").strip()
    if not entity_ref:
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    world_key = resolve_world_entity_key(entity_ref, ctx.context)
    target_char = None
    if world_key:
        sm_char = ctx.context.get("state_manager")
        if sm_char is not None:
            data = sm_char.get_character(world_key)
            if isinstance(data, dict):
                target_char = get_active_character(
                    ctx.context, str(data.get("name") or world_key)
                )
    if target_char is None:
        target_char = get_active_character(ctx.context, entity_ref)
    if target_char is None:
        ext["committed"] = False
        ext["flag"] = "not_in_scene"
        ctx.results.append(ext)
        return
    if is_session_player(target_char, ctx.context):
        ext["committed"] = False
        ext["flag"] = "protected_player"
        ctx.results.append(ext)
        return
    display = str(target_char.get("name") or entity_ref)
    if ctx.dm_firewall is not None and _firewall_blocks(display, ctx.dm_firewall):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return
    ext["entity_id"] = world_key or entity_ref
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_MILESTONE)
def _validate_milestone(ctx: ValidateCtx) -> None:
    ext = ctx.ext
    content = ext.get("content")
    if not content:
        return
    if milestone_is_trivial_scene_beat(str(content)):
        ext["committed"] = False
        ext["flag"] = "milestone_scene_chatter"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.72:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_ITINERARY)
def _validate_itinerary(ctx: ValidateCtx) -> None:
    from engine.session_itinerary import validate_itinerary_change

    ext = ctx.ext
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    err = validate_itinerary_change(ext)
    if err:
        ext["committed"] = False
        ext["flag"] = err
        ctx.results.append(ext)
        return
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_COMPLETE_AGENDA)
def _validate_complete_agenda(ctx: ValidateCtx) -> None:
    ext = ctx.ext
    entity_name = str(ext.get("entity") or "").strip()
    agenda_key = str(ext.get("agenda_key") or "").strip().lower()
    if not entity_name or not agenda_key:
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    if (entity_name.lower(), agenda_key) not in ctx.agenda_allowlist:
        ext["committed"] = False
        ext["flag"] = "unknown_agenda_key"
        ctx.results.append(ext)
        return
    eid = get_entity_id_by_name(entity_name, world_id=ctx.world_id)
    if not eid:
        ext["committed"] = False
        ext["flag"] = "entity_not_found"
        ctx.results.append(ext)
        return
    ext["_entity_id"] = eid
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_SECRET_DISCOVER)
def _validate_secret_discover(ctx: ValidateCtx) -> None:
    from engine.analyst.epistemic_context import authored_secret_id_map
    from engine.secrets import record_discovery

    ext = ctx.ext
    entity_name = str(ext.get("entity") or "").strip()
    raw_sid = str(ext.get("secret_id") or "").strip()
    id_map = authored_secret_id_map(ctx.context)
    canon_sid = id_map.get(raw_sid.lower()) if raw_sid else None
    if not entity_name or not canon_sid:
        ext["committed"] = False
        ext["flag"] = "unknown_secret_id"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    eid = resolve_entity(entity_name, ctx.char_entities)
    if not eid:
        ext["committed"] = False
        ext["flag"] = "entity_not_found"
        ctx.results.append(ext)
        return
    ext["secret_id"] = canon_sid
    ext["_entity_id"] = eid
    record_discovery(ctx.context, canon_sid, entity_name)
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_LORE_INVALIDATE)
def _validate_lore_invalidate(ctx: ValidateCtx) -> None:
    from engine.analyst.epistemic_context import nce_enabled_entry_id_set
    from engine.nce.session_overrides import apply_lore_mutes, resolve_lore_mentions

    ext = ctx.ext
    enabled_ids = nce_enabled_entry_id_set(ctx.context)
    if not enabled_ids:
        ext["committed"] = False
        ext["flag"] = "no_nce_catalog"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    mentions = ext.get("mentions") or []
    entry_ids = [str(x).strip() for x in (ext.get("entry_ids") or []) if str(x).strip()]
    sm = ctx.context.get("state_manager")
    nce = getattr(sm, "nce", None) if sm is not None else None
    if entry_ids:
        unknown = [eid for eid in entry_ids if eid not in enabled_ids]
        if unknown:
            ext["committed"] = False
            ext["flag"] = "unknown_lore_id"
            ext["unknown_entry_ids"] = unknown
            ctx.results.append(ext)
            return
    elif nce is not None:
        entry_ids = resolve_lore_mentions(
            nce,
            mentions,
            strict=True,
            max_per_mention=2,
        )
        entry_ids = [eid for eid in entry_ids if eid in enabled_ids]
    reason = str(ext.get("reason") or ext.get("content") or "").strip()
    if not reason and mentions:
        reason = "; ".join(str(m) for m in mentions if str(m).strip())
    if entry_ids and ctx.persist_changes:
        applied = apply_lore_mutes(
            ctx.context,
            entry_ids,
            int(ctx.turn_number or 0),
            reason=reason or OP_LORE_INVALIDATE,
            source="analyst",
        )
        ext["muted_entry_ids"] = applied
        ext["committed"] = True
        if ctx.session_id:
            log_event(
                session_id=ctx.session_id,
                turn_number=ctx.turn_number,
                event_type=OP_LORE_INVALIDATE,
                content=reason or f"Muted NCE entries: {', '.join(applied)}",
                is_milestone=True,
                witnesses=ctx.turn_witnesses,
            )
    elif entry_ids:
        ext["muted_entry_ids"] = entry_ids
        ext["committed"] = False
        ext["flag"] = "sandbox_only"
    else:
        ext["committed"] = False
        ext["flag"] = "no_matching_lore"
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_RELATION)
def _validate_relation(ctx: ValidateCtx) -> None:
    from engine.director.stage import ILLEGAL_MARKS

    ext = ctx.ext
    subject_name = ext.get("subject")
    predicate = ext.get("predicate")
    object_name = ext.get("object")

    if not subject_name or not predicate or not object_name:
        return

    pred_key = str(predicate or "").strip().lower()
    _LONG_TERM = frozenset({
        "dating", "date", "dates", "boyfriend", "girlfriend", "lover",
        "spouse", "married", "marriage", "partner", "together",
        "friend", "friends", "friendship",
        "enemy", "enemies", "rival",
    })
    if pred_key in _LONG_TERM or pred_key in {m.lower() for m in ILLEGAL_MARKS}:
        ext["committed"] = False
        ext["flag"] = "social_stage_veto"
        ctx.results.append(ext)
        return

    subj_id = resolve_entity(subject_name, ctx.char_entities)
    obj_id = resolve_entity(object_name, ctx.char_entities)

    if ctx.dm_firewall is not None and (
        _firewall_blocks_extra_character(subject_name, ctx.dm_firewall, place_names=ctx.place_names)
        or _firewall_blocks_extra_character(object_name, ctx.dm_firewall, place_names=ctx.place_names)
    ):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return

    if not subj_id or not obj_id:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_scene"
        ctx.results.append(ext)
        return

    validation_status = ctx.validation_status_for(ctx.idx, ext)
    ext["validation_status"] = validation_status

    if validation_status != "clean":
        ext["committed"] = False
        ext["flag"] = validation_status or "ambiguous"
        ctx.results.append(ext)
        return

    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return

    if _relation_is_restated(ext, ctx.context, ctx.session_id, pending=ctx.results):
        ext["committed"] = False
        ext["flag"] = "relation_restated"
        ctx.results.append(ext)
        return

    ext["_subject_id"] = subj_id
    ext["_object_id"] = obj_id
    ext["committed"] = True

    tier = get_confidence_tier(_confidence(ctx))
    if tier == "flag":
        ext["flag"] = "commit_with_warning"
    _sandbox_if_needed(ctx)

    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_VITALS_DELTA)
def _validate_vitals_delta(ctx: ValidateCtx) -> None:
    from engine.context import get_active_character

    ext = ctx.ext
    entity_name = ext.get("entity")
    if not entity_name:
        return

    if ctx.dm_firewall is not None and _firewall_blocks_extra_character(
        entity_name, ctx.dm_firewall, place_names=ctx.place_names
    ):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return

    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return

    target_char = get_active_character(ctx.context, entity_name)
    if not target_char:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_scene"
        ctx.results.append(ext)
        return

    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_TIME_SKIP)
def _validate_time_skip(ctx: ValidateCtx) -> None:
    from engine.chrono.bands import lookup_chrono_band
    from engine.chrono.plan import resolve_analyst_time_skip_plan
    from engine.session_locks import is_time_locked

    ext = ctx.ext
    band = lookup_chrono_band(str(ext.get("band") or ""))
    if band is None or resolve_analyst_time_skip_plan(ext, ctx.context) is None:
        ext["committed"] = False
        ext["flag"] = "invalid_time_skip"
        ctx.results.append(ext)
        return
    if _explicit_time_skip_already_applied(ctx.context) and time_skip_op_matches_applied(
        ctx.context, ext
    ):
        ext["committed"] = False
        ext["flag"] = "already_applied_inline"
        ctx.results.append(ext)
        return
    if is_time_locked(ctx.context):
        ext["committed"] = False
        ext["flag"] = "time_locked"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    ext["band"] = band.id
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_ATTRIBUTE)
def _validate_attribute(ctx: ValidateCtx) -> None:
    from engine.story_objects import (
        bare_mint_token,
        is_story_object_attribute,
        resolve_story_object_target,
        retarget_knowledge_to_card,
    )

    ext = ctx.ext
    entity_name = ext.get("entity")
    attribute = ext.get("attribute")
    new_val = ext.get("new_value")

    if not entity_name or not attribute:
        return

    routed = retarget_knowledge_to_card(str(attribute), new_val, ctx.context)
    if routed:
        ext["attribute"] = routed["attribute"]
        ext["new_value"] = routed["new_value"]
        ext["entity"] = routed["entity"]
        ext["_entity_id"] = routed["entity_id"]
        ext["routed_from"] = attribute
        attribute = routed["attribute"]
        entity_name = routed["entity"]
        new_val = routed["new_value"]

    if is_story_object_attribute(str(attribute)):
        card_id, card_flag = resolve_story_object_target(str(entity_name), ctx.context)
        if not card_id and ext.get("_entity_id") and card_flag != "other_session":
            card_id = int(ext["_entity_id"])
            card_flag = ""
        if not card_id and card_flag != "other_session" and not bare_mint_token(str(entity_name)):
            ext["_ensure_card_label"] = str(entity_name).strip()
            if _confidence(ctx) < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                ctx.results.append(ext)
                return
            ext["committed"] = True
            _sandbox_if_needed(ctx)
            ctx.results.append(ext)
            return
        if not card_id:
            ext["committed"] = False
            ext["flag"] = card_flag or "entity_not_in_session"
            ctx.results.append(ext)
            return
        if _confidence(ctx) < 0.60:
            ext["committed"] = False
            ext["flag"] = "uncertain"
            ctx.results.append(ext)
            return
        ext["_entity_id"] = card_id
        ext["committed"] = True
        _sandbox_if_needed(ctx)
        ctx.results.append(ext)
        return

    entity_state = ctx.db_state.get(str(entity_name)) or {}
    snapped = snap_inventory_key(str(attribute), entity_state.keys())
    if snapped != attribute:
        ext["attribute_as_extracted"] = attribute
        ext["attribute"] = snapped
        attribute = snapped

    conflict = inventory_precondition_conflict(
        str(attribute), ext.get("old_value"), entity_state.get(attribute), new_val
    )
    if conflict:
        ext["committed"] = False
        ext["flag"] = "contradiction"
        ext["validation_status"] = "contradiction"
        ext["contradiction_reason"] = conflict
        ctx.results.append(ext)
        return

    if not is_allowed_analyst_attribute(attribute):
        ext["committed"] = False
        ext["flag"] = "disallowed_key"
        ctx.results.append(ext)
        return

    if str(attribute).startswith("location.") and not is_location_value_sane(new_val):
        ext["committed"] = False
        ext["flag"] = "invalid_location"
        ctx.results.append(ext)
        return

    prepare_mood_attribute_extraction(ext, entity_state)

    if _attribute_is_restated(ext, entity_state):
        ext["committed"] = False
        ext["flag"] = "attr_restated"
        ctx.results.append(ext)
        return

    if str(ext.get("attribute") or "").strip() == "location.current":
        from engine.session_locks import is_location_locked

        if is_location_locked(ctx.context):
            ext["committed"] = False
            ext["flag"] = "location_locked"
            ctx.results.append(ext)
            return
        try:
            move_turn = int(ctx.context.get("_explicit_location_move_turn"))
            turn_no = int(ctx.context.get("turn_count") or 0)
        except (TypeError, ValueError):
            move_turn = None
            turn_no = -1
        from engine.location import same_location_label

        new_loc = str(ext.get("new_value") or "").strip()
        if (
            move_turn is not None
            and move_turn == turn_no
            and same_location_label(ctx.context.get("scene"), new_loc)
        ):
            ext["committed"] = False
            ext["flag"] = "scene_already_committed"
            ctx.results.append(ext)
            return

    if _location_extract_is_interior(ext, ctx.context):
        ext["committed"] = False
        ext["flag"] = "location_interior"
        ctx.results.append(ext)
        return

    if _location_extract_ungrounded(ext, ctx.context, ctx.message):
        ext["committed"] = False
        ext["flag"] = "location_not_in_turn"
        ctx.results.append(ext)
        return

    eid = resolve_entity(entity_name, ctx.target_entities)

    if ctx.dm_firewall is not None and _firewall_blocks_extra_character(
        entity_name, ctx.dm_firewall, place_names=ctx.place_names
    ):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return

    if not eid:
        eid = ctx.resolve_offcast_arrival_location(
            ext,
            context=ctx.context,
            message=ctx.message,
            world_id=ctx.world_id,
        )
    if not eid:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_scene"
        ctx.results.append(ext)
        return

    validation_status = ctx.validation_status_for(ctx.idx, ext)
    ext["validation_status"] = validation_status

    if validation_status != "clean":
        ext["committed"] = False
        ext["flag"] = validation_status or "ambiguous"
        ctx.results.append(ext)
        return

    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return

    ext["_entity_id"] = eid
    ext["committed"] = True

    tier = get_confidence_tier(_confidence(ctx))
    if tier == "flag":
        ext["flag"] = "commit_with_warning"
    _sandbox_if_needed(ctx)

    ctx.results.append(ext)


def dispatch_validate(ctx: ValidateCtx, ext_type: str) -> None:
    handler = VALIDATE_REGISTRY.get(ext_type)
    if handler is not None:
        handler(ctx)


__all__ = [
    "DEFAULT_OP_TYPE",
    "VALIDATE_REGISTRY",
    "ValidateCtx",
    "dispatch_validate",
]