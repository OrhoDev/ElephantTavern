import json
from typing import Any, Callable, Dict, List, Optional

from engine.analyst.attributes import (
    inventory_precondition_conflict,
    is_allowed_analyst_attribute,
    is_location_value_sane,
    prepare_mood_attribute_extraction,
    snap_inventory_key,
)
from engine.analyst.extract import (
    _entity_named_in_text,
    get_confidence_tier,
    material_empty_retry_feedback,
    resolve_entity,
    run_extractor,
)
from engine.analyst.time_skip import (
    _explicit_time_skip_already_applied,
    maybe_inject_explicit_time_skip,
    prepare_time_skip_gate_for_analyst_phase,
    time_skip_op_matches_applied,
)
from engine.analyst.validate import (
    PLAYER_MOOD_OWNED_FLAG,
    _apply_physical_validator_bypass,
    _attribute_is_restated,
    _build_dm_firewall,
    _firewall_blocks,
    _firewall_blocks_extra_character,
    _is_player_owned_mood,
    _location_extract_is_interior,
    _physical_validator_bypass,
    _location_extract_ungrounded,
    _relation_is_restated,
    _skip_validator_llm,
    _spawn_is_scheduled,
    milestone_is_trivial_scene_beat,
    run_bulk_validator_detailed,
)
from engine.ese_apply import apply_ese_ops
from engine.memory_store import (
    get_non_character_entities,
    log_event,
    world_id_from_context,
)


def _resolve_offcast_arrival_location(
    ext: Dict[str, Any],
    *,
    context: Dict[str, Any],
    message: str,
    world_id: str,
) -> Optional[int]:
    """World-DB id for an off-cast NPC whose location.current matches the live scene."""
    if str(ext.get("attribute") or "").strip() != "location.current":
        return None
    from engine.location import same_location_label
    from engine.memory_store import get_entity_id_by_name
    from engine.presence.arrival import _allow_spawn
    from engine.presence.roster import is_entity_in_active_scene, resolve_world_entity_key

    new_loc = str(ext.get("new_value") or "").strip()
    if not new_loc or not same_location_label(context.get("scene"), new_loc):
        return None
    entity_name = str(ext.get("entity") or "").strip()
    if not entity_name:
        return None
    world_key = resolve_world_entity_key(entity_name, context)
    if not world_key or is_entity_in_active_scene(world_key, context):
        return None
    lower = str(message or "").lower()
    display = entity_name
    sm = context.get("state_manager")
    if sm is not None:
        data = sm.get_character(world_key)
        if isinstance(data, dict):
            display = str(data.get("name") or entity_name).strip() or entity_name
    if not (
        _entity_named_in_text(entity_name, lower) or _entity_named_in_text(display, lower)
    ):
        return None
    eid = get_entity_id_by_name(display, world_id=world_id) or get_entity_id_by_name(
        entity_name, world_id=world_id
    )
    if not eid:
        return None
    _allow_spawn(context, world_key, display, entity_name)
    return int(eid)


def analyst_commit_failed(pipeline: Optional[dict]) -> bool:
    """Closed-form regex may write a fact only after a real analyst failure.

    An empty extract and a successful extract that omits place, time, or
    inventory are decisions. Deferred work has not failed yet.
    """
    if not isinstance(pipeline, dict):
        return True
    if pipeline.get("deferred"):
        return False
    status = str(pipeline.get("status") or "").strip().lower()
    reason = str(pipeline.get("reason") or "").strip().lower()
    if status == "error" or reason in {"worker_timeout", "invalid_json"}:
        return True
    if pipeline.get("error") and status not in {"success", "skipped"}:
        return True
    # Post-sync marker when the stage never started (analyst off, continuation,
    # command). A pipeline ``status: skipped`` is an empty extract, not this.
    if pipeline.get("skipped") is True and status not in {"skipped", "success"}:
        return True
    return False


def execute_analyst_pipeline(
    message: str,
    context: Dict[str, Any],
    ask_fn: Callable,
    *,
    classifier_ask_fn: Optional[Callable] = None,
    persist_changes: bool = True,
    intent_plan: str = "",
    turn_events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run extract → validate → commit. persist_changes=False skips DB writes."""
    from engine.memory_store import (
        get_entity_id_by_name,
        resolve_entity_attributes_for_context,
        resolve_memory_event_id,
    )
    from engine.witness_utils import filter_extractions_by_witnesses, witnesses_from_context

    session_id = resolve_memory_event_id(context)
    turn_number = context.get("turn_count", 0)
    dm_firewall = _build_dm_firewall(context)
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = "isolated"

    scene = context.get("scene", "")
    chars = [c["name"] for c in context.get("characters", [])]
    turn_witnesses = witnesses_from_context(context)
    context["_turn_witnesses"] = turn_witnesses

    db_state = {}
    char_entities = {}
    for c in chars:
        eid = get_entity_id_by_name(c, world_id=world_id)
        if eid:
            char_entities[eid] = c
    if scene:
        sid = get_entity_id_by_name(scene, world_id=world_id)
        if sid:
            char_entities[sid] = scene

    # Places and objects can hold state too, but only when the prose names
    # them this turn — never via a global name scan. Sandbox Talk uses the same
    # rule; extra *characters* stay firewalled below.
    scene_object_entities: Dict[int, str] = {}
    message_lower = str(message or "").lower()
    for obj_name, obj_id in get_non_character_entities(world_id=world_id).items():
        if obj_id in char_entities:
            continue
        if _entity_named_in_text(str(obj_name), message_lower):
            scene_object_entities[obj_id] = obj_name
    target_entities: Dict[int, str] = {**char_entities, **scene_object_entities}

    world_roster: List[str] = []
    sm = context.get("state_manager")
    if sm is not None:
        scene_keys: set[str] = set()
        for c in context.get("characters") or []:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("character_id") or "").strip().lower()
            if cid:
                scene_keys.add(cid)
            name = str(c.get("name") or "").strip().lower()
            if name:
                scene_keys.add(name)
        for key in getattr(sm, "characters", {}) or {}:
            key_s = str(key).strip()
            if not key_s:
                continue
            if key_s.lower() in scene_keys:
                continue
            world_roster.append(key_s)
        world_roster.sort(key=str.lower)

    if target_entities:
        bulk_attrs = resolve_entity_attributes_for_context(list(target_entities.keys()), context)
        for eid, name in target_entities.items():
            db_state[name] = bulk_attrs.get(eid, {})

    scene_objects = sorted(scene_object_entities.values(), key=str.lower)
    place_names = {
        str(n).strip().lower()
        for n in scene_object_entities.values()
        if str(n).strip()
    }
    if scene:
        place_names.add(str(scene).strip().lower())

    from engine.agenda_manager import active_agendas_for_extractor, complete_agenda_allowlist

    active_agenda_rows: List[Dict[str, str]] = []
    agenda_allowlist: set = set()
    if session_id:
        try:
            names_for_agenda = list(chars)
            for w in turn_witnesses or []:
                ws = str(w or "").strip()
                if ws:
                    names_for_agenda.append(ws)
            active_agenda_rows = active_agendas_for_extractor(
                int(session_id), world_id, names_for_agenda
            )
            agenda_allowlist = complete_agenda_allowlist(
                int(session_id), world_id, names_for_agenda
            )
        except Exception:
            active_agenda_rows = []
            agenda_allowlist = set()

    db_state_json = json.dumps(db_state)
    extraction_mode = str(context.get("_dpr_mode") or "combat").strip().lower()
    from engine.analyst.schema_context import AnalystSchemaContext

    schema_context = AnalystSchemaContext.from_pipeline_inputs(
        relevant_db_state_json=db_state_json,
        roster=chars,
        world_roster=world_roster,
        witnesses=turn_witnesses,
        scene_objects=scene_objects,
        agenda_allowlist=agenda_allowlist,
        context=context,
    )

    extract_debug: Dict[str, Any] = {}

    def _call_extractor(*, retry_feedback: str = "") -> List[Dict[str, Any]]:
        return run_extractor(
            message,
            db_state_json,
            ask_fn,
            roster=chars,
            witnesses=turn_witnesses,
            intent_plan=intent_plan,
            extraction_mode=extraction_mode,
            world_roster=world_roster,
            scene_objects=scene_objects,
            retry_feedback=retry_feedback,
            extract_debug=extract_debug,
            active_agendas=active_agenda_rows,
            schema_context=schema_context,
            user_input=str(context.get("_turn_user_input") or ""),
            narration=str(context.get("_turn_narration") or ""),
            extract_context=context,
        )

    try:
        extractions = _call_extractor()
    except Exception as ex:
        print(f"[analyst] extractor failed: {ex}")
        extractions = []
        extract_debug["parse"] = "error"

    material = context.get("_analyst_material") if isinstance(context, dict) else None
    if (
        extract_debug.get("parse") == "empty"
        and isinstance(material, dict)
        and material.get("hit")
        and not extract_debug.get("material_retry")
    ):
        extract_debug["material_retry"] = True
        prior_raw = extract_debug.get("raw_response_preview")
        if prior_raw:
            extract_debug["raw_response_preview_before_retry"] = prior_raw
        try:
            extractions = _call_extractor(
                retry_feedback=material_empty_retry_feedback(material)
            )
        except Exception as ex:
            print(f"[analyst] material retry failed: {ex}")
            extractions = []
            extract_debug["parse"] = "error"
    context["_analyst_extract_ran"] = True
    extractions = filter_extractions_by_witnesses(
        extractions, turn_witnesses, exempt_entities=scene_objects
    )
    prepare_time_skip_gate_for_analyst_phase(context)
    extract_failed = str(extract_debug.get("parse") or "") in {"error", "invalid_json"}
    extractions = maybe_inject_explicit_time_skip(
        message,
        extractions,
        context,
        user_input=context.get("_turn_user_input"),
        narration=context.get("_turn_narration"),
        classifier_ask_fn=classifier_ask_fn,
        allow_closed_fallback=extract_failed,
    )
    # Same-site arrivals stay Python-owned. The extractor schema omits spawn.
    # Walk-away prose does not despawn; site travel, /remove, and God Mode do.
    from engine.presence.arrival import maybe_inject_scene_arrival

    extractions = maybe_inject_scene_arrival(message, extractions, context)
    context["_last_analyst_extractions"] = list(extractions or [])
    # Keep at most one combat_state; prefer highest confidence.
    combat_states = [e for e in extractions if e.get("type") == "combat_state"]
    if len(combat_states) > 1:
        combat_states.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = combat_states[0]
        extractions = [e for e in extractions if e.get("type") != "combat_state"]
        extractions.insert(0, keep)

    classification = {
        "state_relevant": bool(extractions),
        "confidence": 1.0 if extractions else 0.95,
        "categories": [],
        "source": "extractor",
    }

    if not extractions:
        parse_kind = str(extract_debug.get("parse") or "")
        if parse_kind in {"invalid_json", "error"}:
            return {
                "status": "error",
                "reason": parse_kind,
                "classification": classification,
                "extract_debug": extract_debug,
            }
        claimed = extract_debug.get("claimed")
        if parse_kind == "rejected":
            reason = (
                f"Extractor proposed {claimed} change(s); none survived normalization."
                if isinstance(claimed, int)
                else "Extractor proposed changes; none survived normalization."
            )
            return {
                "status": "skipped",
                "reason": reason,
                "classification": classification,
                "extract_debug": extract_debug,
            }
        return {
            "status": "skipped",
            "reason": "Extractor returned no durable changes.",
            "classification": classification,
            "extract_debug": extract_debug,
        }

    from engine.context import get_active_character
    from engine.presence import (
        is_entity_in_active_scene,
        resolve_world_entity_key,
    )

    results = []
    vitals_applied: Dict[str, set] = {}

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"

    def _build_validation_targets(rows: List[Dict[str, Any]]):
        bypassed: set[int] = set()
        targets: List[tuple[int, Dict[str, Any]]] = []
        for idx, ext in enumerate(rows):
            ext_type = ext.get("type", "attribute")
            if ext_type in {
                "milestone",
                "complete_agenda",
                "secret_discover",
                "lore_invalidate",
                "combat_state",
                "spawn_entity",
                "despawn_entity",
            }:
                continue
            if _is_player_owned_mood(ext, context):
                rows[idx]["flag"] = PLAYER_MOOD_OWNED_FLAG
                continue
            if _physical_validator_bypass(ext):
                bypassed.add(idx)
                _apply_physical_validator_bypass(rows[idx])
                continue
            if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
                continue
            targets.append((idx, ext))
        return bypassed, targets

    bypassed_indices, validation_targets = _build_validation_targets(extractions)
    analyst_strict = bool((context.get("systems") or {}).get("analyst_strict"))
    if not analyst_strict:
        validation_targets = []
    validation_detailed = (
        run_bulk_validator_detailed(validation_targets, db_state, ask_fn)
        if validation_targets
        else {}
    )
    validation_map = {
        idx: str(row.get("status") or "ambiguous")
        for idx, row in validation_detailed.items()
    }

    validate_retry_info: Dict[str, Any] = {"attempted": False, "retry_count": 0}

    default_validation = "ambiguous"

    def validation_status_for(idx: int, ext: Dict[str, Any]) -> str:
        if idx in bypassed_indices or _physical_validator_bypass(ext):
            return "clean"
        if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
            return "clean"
        return validation_map.get(idx, default_validation)

    def validate_extraction(ext, idx: int):
        ext_type = ext.get("type", "attribute")
        confidence = ext.get("confidence", 1.0)

        if ext.get("flag") == "witness_blocked":
            ext["committed"] = False
            results.append(ext)
            return None

        if ext.get("flag") == PLAYER_MOOD_OWNED_FLAG or _is_player_owned_mood(ext, context):
            ext["committed"] = False
            ext["flag"] = PLAYER_MOOD_OWNED_FLAG
            results.append(ext)
            return None

        if ext_type == "combat_state":
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "spawn_entity":
            entity_ref = str(ext.get("entity_id") or "").strip()
            if not entity_ref:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            world_key = resolve_world_entity_key(entity_ref, context)
            if not world_key:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_world"
                results.append(ext)
                return None
            sm_char = context.get("state_manager")
            display = entity_ref
            if sm_char is not None:
                data = sm_char.get_character(world_key)
                if isinstance(data, dict):
                    display = str(data.get("name") or world_key)
            if dm_firewall is not None and _firewall_blocks(display, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            if is_entity_in_active_scene(world_key, context):
                ext["committed"] = False
                ext["flag"] = "already_in_scene"
                results.append(ext)
                return None
            if not _spawn_is_scheduled(world_key, display, context):
                ext["committed"] = False
                ext["flag"] = "spawn_not_scheduled"
                results.append(ext)
                return None
            ext["entity_id"] = world_key
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "despawn_entity":
            entity_ref = str(ext.get("entity_id") or "").strip()
            if not entity_ref:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            world_key = resolve_world_entity_key(entity_ref, context)
            target_char = None
            if world_key:
                sm_char = context.get("state_manager")
                if sm_char is not None:
                    data = sm_char.get_character(world_key)
                    if isinstance(data, dict):
                        target_char = get_active_character(
                            context, str(data.get("name") or world_key)
                        )
            if target_char is None:
                target_char = get_active_character(context, entity_ref)
            if target_char is None:
                ext["committed"] = False
                ext["flag"] = "not_in_scene"
                results.append(ext)
                return None
            from engine.context import is_session_player

            if is_session_player(target_char, context):
                ext["committed"] = False
                ext["flag"] = "protected_player"
                results.append(ext)
                return None
            display = str(target_char.get("name") or entity_ref)
            if dm_firewall is not None and _firewall_blocks(display, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            ext["entity_id"] = world_key or entity_ref
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "milestone":
            content = ext.get("content")
            if not content:
                return None
            if milestone_is_trivial_scene_beat(str(content)):
                ext["committed"] = False
                ext["flag"] = "milestone_scene_chatter"
                results.append(ext)
                return None
            if confidence < 0.72:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "itinerary":
            from engine.session_itinerary import validate_itinerary_change

            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            err = validate_itinerary_change(ext)
            if err:
                ext["committed"] = False
                ext["flag"] = err
                results.append(ext)
                return None
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "complete_agenda":
            entity_name = str(ext.get("entity") or "").strip()
            agenda_key = str(ext.get("agenda_key") or "").strip().lower()
            if not entity_name or not agenda_key:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            if (entity_name.lower(), agenda_key) not in agenda_allowlist:
                ext["committed"] = False
                ext["flag"] = "unknown_agenda_key"
                results.append(ext)
                return None
            eid = get_entity_id_by_name(entity_name, world_id=world_id)
            if not eid:
                ext["committed"] = False
                ext["flag"] = "entity_not_found"
                results.append(ext)
                return None
            ext["_entity_id"] = eid
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "secret_discover":
            from engine.analyst.epistemic_context import authored_secret_id_map
            from engine.secrets import record_discovery

            entity_name = str(ext.get("entity") or "").strip()
            raw_sid = str(ext.get("secret_id") or "").strip()
            id_map = authored_secret_id_map(context)
            canon_sid = id_map.get(raw_sid.lower()) if raw_sid else None
            if not entity_name or not canon_sid:
                ext["committed"] = False
                ext["flag"] = "unknown_secret_id"
                results.append(ext)
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            eid = resolve_entity(entity_name, char_entities)
            if not eid:
                ext["committed"] = False
                ext["flag"] = "entity_not_found"
                results.append(ext)
                return None
            ext["secret_id"] = canon_sid
            ext["_entity_id"] = eid
            record_discovery(context, canon_sid, entity_name)
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "lore_invalidate":
            from engine.analyst.epistemic_context import nce_enabled_entry_id_set
            from engine.nce.session_overrides import apply_lore_mutes, resolve_lore_mentions

            enabled_ids = nce_enabled_entry_id_set(context)
            if not enabled_ids:
                ext["committed"] = False
                ext["flag"] = "no_nce_catalog"
                results.append(ext)
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            mentions = ext.get("mentions") or []
            entry_ids = [str(x).strip() for x in (ext.get("entry_ids") or []) if str(x).strip()]
            sm = context.get("state_manager")
            nce = getattr(sm, "nce", None) if sm is not None else None
            if entry_ids:
                unknown = [eid for eid in entry_ids if eid not in enabled_ids]
                if unknown:
                    ext["committed"] = False
                    ext["flag"] = "unknown_lore_id"
                    ext["unknown_entry_ids"] = unknown
                    results.append(ext)
                    return None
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
            if entry_ids and persist_changes:
                applied = apply_lore_mutes(
                    context,
                    entry_ids,
                    int(turn_number or 0),
                    reason=reason or "lore_invalidate",
                    source="analyst",
                )
                ext["muted_entry_ids"] = applied
                ext["committed"] = True
                if session_id:
                    log_event(
                        session_id=session_id,
                        turn_number=turn_number,
                        event_type="lore_invalidate",
                        content=reason or f"Muted NCE entries: {', '.join(applied)}",
                        is_milestone=True,
                        witnesses=turn_witnesses,
                    )
            elif entry_ids:
                ext["muted_entry_ids"] = entry_ids
                ext["committed"] = False
                ext["flag"] = "sandbox_only"
            else:
                ext["committed"] = False
                ext["flag"] = "no_matching_lore"
            results.append(ext)
            return None

        if ext_type == "relation":
            subject_name = ext.get("subject")
            predicate = ext.get("predicate")
            object_name = ext.get("object")
            
            if not subject_name or not predicate or not object_name:
                return None

            from engine.director.stage import ILLEGAL_MARKS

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
                results.append(ext)
                return None
                
            # Scene roster only (no global name lookup; prevents cross-entity mutation).
            subj_id = resolve_entity(subject_name, char_entities)
            obj_id = resolve_entity(object_name, char_entities)

            if dm_firewall is not None and (
                _firewall_blocks_extra_character(subject_name, dm_firewall, place_names=place_names)
                or _firewall_blocks_extra_character(object_name, dm_firewall, place_names=place_names)
            ):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if not subj_id or not obj_id:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            validation_status = validation_status_for(idx, ext)
            ext["validation_status"] = validation_status

            if validation_status != "clean":
                ext["committed"] = False
                ext["flag"] = validation_status or "ambiguous"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            if _relation_is_restated(ext, context, session_id, pending=results):
                ext["committed"] = False
                ext["flag"] = "relation_restated"
                results.append(ext)
                return None

            ext["_subject_id"] = subj_id
            ext["_object_id"] = obj_id
            ext["committed"] = True
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            
            results.append(ext)
            return None

        if ext_type == "vitals_delta":
            entity_name = ext.get("entity")
            if not entity_name:
                return None

            if dm_firewall is not None and _firewall_blocks_extra_character(
                entity_name, dm_firewall, place_names=place_names
            ):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            target_char = get_active_character(context, entity_name)
            if not target_char:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "time_skip":
            from engine.chrono.bands import lookup_chrono_band
            from engine.chrono.plan import resolve_analyst_time_skip_plan

            band = lookup_chrono_band(str(ext.get("band") or ""))
            if band is None or resolve_analyst_time_skip_plan(ext, context) is None:
                ext["committed"] = False
                ext["flag"] = "invalid_time_skip"
                results.append(ext)
                return None
            if _explicit_time_skip_already_applied(context) and time_skip_op_matches_applied(
                context, ext
            ):
                ext["committed"] = False
                ext["flag"] = "already_applied_inline"
                results.append(ext)
                return None
            from engine.session_locks import is_time_locked

            if is_time_locked(context):
                ext["committed"] = False
                ext["flag"] = "time_locked"
                results.append(ext)
                return None
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            ext["band"] = band.id
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "attribute":
            entity_name = ext.get("entity")
            attribute = ext.get("attribute")
            new_val = ext.get("new_value")
            
            if not entity_name or not attribute:
                return None

            from engine.story_objects import (
                bare_mint_token,
                is_story_object_attribute,
                resolve_story_object_target,
                retarget_knowledge_to_card,
            )

            routed = retarget_knowledge_to_card(str(attribute), new_val, context)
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
                card_id, card_flag = resolve_story_object_target(str(entity_name), context)
                if not card_id and ext.get("_entity_id") and card_flag != "other_session":
                    card_id = int(ext["_entity_id"])
                    card_flag = ""
                if not card_id and card_flag != "other_session" and not bare_mint_token(str(entity_name)):
                    ext["_ensure_card_label"] = str(entity_name).strip()
                    if confidence < 0.60:
                        ext["committed"] = False
                        ext["flag"] = "uncertain"
                        results.append(ext)
                        return None
                    ext["committed"] = True
                    if not persist_changes:
                        ext["flag"] = "sandbox_only"
                    results.append(ext)
                    return None
                if not card_id:
                    ext["committed"] = False
                    ext["flag"] = card_flag or "entity_not_in_session"
                    results.append(ext)
                    return None
                if confidence < 0.60:
                    ext["committed"] = False
                    ext["flag"] = "uncertain"
                    results.append(ext)
                    return None
                ext["_entity_id"] = card_id
                ext["committed"] = True
                if not persist_changes:
                    ext["flag"] = "sandbox_only"
                results.append(ext)
                return None

            entity_state = db_state.get(str(entity_name)) or {}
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
                results.append(ext)
                return None

            if not is_allowed_analyst_attribute(attribute):
                ext["committed"] = False
                ext["flag"] = "disallowed_key"
                results.append(ext)
                return None

            if str(attribute).startswith("location.") and not is_location_value_sane(new_val):
                ext["committed"] = False
                ext["flag"] = "invalid_location"
                results.append(ext)
                return None

            prepare_mood_attribute_extraction(ext, entity_state)

            if _attribute_is_restated(ext, entity_state):
                ext["committed"] = False
                ext["flag"] = "attr_restated"
                results.append(ext)
                return None

            if str(ext.get("attribute") or "").strip() == "location.current":
                from engine.session_locks import is_location_locked

                if is_location_locked(context):
                    ext["committed"] = False
                    ext["flag"] = "location_locked"
                    results.append(ext)
                    return None
                try:
                    move_turn = int(context.get("_explicit_location_move_turn"))
                    turn_no = int(context.get("turn_count") or 0)
                except (TypeError, ValueError):
                    move_turn = None
                    turn_no = -1
                from engine.location import same_location_label

                new_loc = str(ext.get("new_value") or "").strip()
                if (
                    move_turn is not None
                    and move_turn == turn_no
                    and same_location_label(context.get("scene"), new_loc)
                ):
                    ext["committed"] = False
                    ext["flag"] = "scene_already_committed"
                    results.append(ext)
                    return None

            if _location_extract_is_interior(ext, context):
                ext["committed"] = False
                ext["flag"] = "location_interior"
                results.append(ext)
                return None

            if _location_extract_ungrounded(ext, context, message):
                ext["committed"] = False
                ext["flag"] = "location_not_in_turn"
                results.append(ext)
                return None

            # Scene-scoped resolution only. Includes places/objects the message
            # named this turn; no global name fallback.
            eid = resolve_entity(entity_name, target_entities)

            if dm_firewall is not None and _firewall_blocks_extra_character(
                entity_name, dm_firewall, place_names=place_names
            ):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if not eid:
                # Off-cast world NPC arriving at the live scene: durable location
                # stamp is allowed once Python scheduled the matching spawn.
                eid = _resolve_offcast_arrival_location(
                    ext,
                    context=context,
                    message=message,
                    world_id=world_id,
                )
            if not eid:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            validation_status = validation_status_for(idx, ext)
            ext["validation_status"] = validation_status

            if validation_status != "clean":
                ext["committed"] = False
                ext["flag"] = validation_status or "ambiguous"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            ext["_entity_id"] = eid
            ext["committed"] = True
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            if not persist_changes:
                ext["flag"] = "sandbox_only"
                
            results.append(ext)

    for idx, ext in enumerate(extractions):
        validate_extraction(ext, idx)

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"
    committed_ops = [ext for ext in results if ext.get("committed")]
    ese_out = apply_ese_ops(
        committed_ops,
        context,
        turn_events=turn_events,
        session_id=session_id,
        turn_number=turn_number,
        persist_changes=persist_changes,
        char_entities=char_entities,
        turn_witnesses=turn_witnesses,
        social_mode=social_mode,
    )
    archive_overflow = list(extract_debug.get("archive_overflow") or [])
    if isinstance(ese_out, dict):
        ese_out["archive_overflow"] = archive_overflow
    if persist_changes and session_id and isinstance(ese_out, dict):
        from engine.memory.archive import write_analyst_archive

        write_analyst_archive(int(session_id), int(turn_number or 0), archive_overflow)
    for ent, kinds in (ese_out.get("vitals_applied") or {}).items():
        vitals_applied.setdefault(str(ent).strip().lower(), set()).update(kinds)

    return {
        "status": "success",
        "extractions": results,
        "persist_changes": bool(persist_changes),
        "classification": classification,
        "ese_ledger": ese_out,
        "vitals_applied": {k: sorted(v) for k, v in vitals_applied.items()},
        "validation_bypass": {
            "physical_count": len(bypassed_indices),
            "validator_called": bool(validation_targets),
            "validated_count": len(validation_targets),
            "validator_parse": (
                "invalid_json"
                if validation_targets
                and all(
                    str(validation_map.get(idx) or "") == "error"
                    for idx, _ in validation_targets
                )
                else "ok"
            ),
        },
        "validate_retry": validate_retry_info,
        "extract_debug": extract_debug,
    }
