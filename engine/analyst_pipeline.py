import json
from typing import Any, Callable, Dict, List, Optional

from engine.analyst_attributes import (
    inventory_precondition_conflict,
    is_allowed_analyst_attribute,
    is_location_value_sane,
    snap_inventory_key,
)
from engine.analyst_extract import (
    _entity_named_in_text,
    get_confidence_tier,
    resolve_entity,
    run_extractor,
)
from engine.analyst_despawn import maybe_inject_scene_despawn
from engine.analyst_time_skip import (
    _explicit_time_skip_already_applied,
    maybe_inject_explicit_time_skip,
)
from engine.analyst_validate import (
    PLAYER_MOOD_OWNED_FLAG,
    _apply_physical_validator_bypass,
    _attribute_is_restated,
    _build_dm_firewall,
    _firewall_blocks,
    _firewall_blocks_extra_character,
    _is_player_owned_mood,
    _location_extract_is_interior,
    _physical_validator_bypass,
    _player_location_ungrounded,
    _skip_validator_llm,
    _spawn_is_scheduled,
    run_bulk_validator_detailed,
)
from engine.ese_apply import apply_ese_ops
from engine.memory_store import (
    get_non_character_entities,
    log_event,
    world_id_from_context,
)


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
    from engine.memory_store import resolve_memory_event_id
    from engine.witness_utils import filter_extractions_by_witnesses, witnesses_from_context
    from engine.analyst import get_entity_id_by_name, resolve_entity_attributes_for_context

    validator_fn = classifier_ask_fn if classifier_ask_fn is not None else ask_fn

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

    extract_debug: Dict[str, Any] = {}
    try:
        extractions = run_extractor(
            message,
            json.dumps(db_state),
            ask_fn,
            roster=chars,
            witnesses=turn_witnesses,
            intent_plan=intent_plan,
            extraction_mode=str(context.get("_dpr_mode") or "combat").strip().lower(),
            world_roster=world_roster,
            scene_objects=scene_objects,
            extract_debug=extract_debug,
            active_agendas=active_agenda_rows,
        )
    except Exception as ex:
        print(f"[analyst] extractor failed: {ex}")
        extractions = []
        extract_debug["parse"] = "error"
    extractions = filter_extractions_by_witnesses(
        extractions, turn_witnesses, exempt_entities=scene_objects
    )
    extractions = maybe_inject_explicit_time_skip(message, extractions, context)
    extractions = maybe_inject_scene_despawn(message, extractions, context)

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
        if extract_debug.get("parse") == "invalid_json":
            return {
                "status": "error",
                "reason": "invalid_json",
                "classification": classification,
            }
        return {
            "status": "skipped",
            "reason": "Extractor returned no durable changes.",
            "classification": classification,
        }

    from engine.context import get_active_character
    from engine.scene_roster import (
        is_entity_in_active_scene,
        resolve_world_entity_key,
    )

    results = []
    vitals_applied: Dict[str, set] = {}

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"
    te = context.get("token_economy") if isinstance(context.get("token_economy"), dict) else {}

    def _dedupe_combat_state(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cs = [e for e in rows if e.get("type") == "combat_state"]
        if len(cs) <= 1:
            return rows
        cs.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = cs[0]
        out = [e for e in rows if e.get("type") != "combat_state"]
        out.insert(0, keep)
        return out

    def _build_validation_targets(rows: List[Dict[str, Any]]):
        bypassed: set[int] = set()
        targets: List[tuple[int, Dict[str, Any]]] = []
        for idx, ext in enumerate(rows):
            ext_type = ext.get("type", "attribute")
            if ext_type in {
                "milestone",
                "complete_agenda",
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
    validation_detailed = (
        run_bulk_validator_detailed(validation_targets, db_state, validator_fn)
        if validation_targets
        else {}
    )
    validation_map = {
        idx: str(row.get("status") or "ambiguous") for idx, row in validation_detailed.items()
    }

    max_retries = int(te.get("analyst_validate_max_retries") or 1) if te.get("analyst_validate_retry") else 0
    max_retries = max(0, min(max_retries, 3))
    validate_retry_info: Dict[str, Any] = {"attempted": False, "retry_count": 0}
    
    retry_count = 0
    accumulated_feedback = []
    
    while retry_count < max_retries and validation_targets:
        contradicted = [
            (idx, ext, validation_detailed.get(idx) or {})
            for idx, ext in validation_targets
            if str((validation_detailed.get(idx) or {}).get("status") or "") == "contradiction"
        ]
        if not contradicted:
            break
            
        retry_count += 1
        validate_retry_info["attempted"] = True
        if "first_contradiction_count" not in validate_retry_info:
            validate_retry_info["first_contradiction_count"] = len(contradicted)
            validate_retry_info["triggered_by"] = ["contradiction"]
            
        feedback_lines = [f"Attempt {retry_count} failures:"]
        for idx, ext, detail in contradicted[:8]:
            reason = str(detail.get("reason") or "").strip() or "contradiction"
            feedback_lines.append(
                f"- type={ext.get('type')} entity={ext.get('entity') or ext.get('subject') or '?'}: {reason}"
            )
        accumulated_feedback.extend(feedback_lines)
        
        retry_feedback = "Rejected extractions (do not repeat these):\n" + "\n".join(accumulated_feedback)
        
        extractions = run_extractor(
            message,
            json.dumps(db_state),
            ask_fn,
            roster=chars,
            witnesses=turn_witnesses,
            intent_plan=intent_plan,
            extraction_mode=str(context.get("_dpr_mode") or "combat").strip().lower(),
            world_roster=world_roster,
            scene_objects=scene_objects,
            retry_feedback=retry_feedback,
            active_agendas=active_agenda_rows,
        )
        extractions = filter_extractions_by_witnesses(
            extractions, turn_witnesses, exempt_entities=scene_objects
        )
        extractions = _dedupe_combat_state(extractions)
        
        if not extractions:
            validate_retry_info["final_validated_count"] = 0
            validate_retry_info["empty_after_retry"] = True
            break
            
        classification["state_relevant"] = True
        bypassed_indices, validation_targets = _build_validation_targets(extractions)
        validation_detailed = (
            run_bulk_validator_detailed(validation_targets, db_state, validator_fn)
            if validation_targets
            else {}
        )
        validation_map = {
            idx: str(row.get("status") or "ambiguous")
            for idx, row in validation_detailed.items()
        }
        
    if validate_retry_info["attempted"]:
        validate_retry_info["retry_count"] = retry_count
        if not validate_retry_info.get("empty_after_retry"):
            validate_retry_info["final_validated_count"] = len(validation_targets)
        else:
            return {
                "status": "skipped",
                "reason": "Extractor returned no durable changes after validate retry.",
                "classification": {
                    "state_relevant": False,
                    "confidence": 0.95,
                    "categories": [],
                    "source": "extractor",
                },
                "validate_retry": validate_retry_info,
            }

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
            if not content: return None
            if confidence >= 0.60:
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

        if ext_type == "lore_invalidate":
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            mentions = ext.get("mentions") or []
            entry_ids = [str(x).strip() for x in (ext.get("entry_ids") or []) if str(x).strip()]
            sm = context.get("state_manager")
            nce = getattr(sm, "nce", None) if sm is not None else None
            if not entry_ids and nce is not None:
                from engine.nce.session_overrides import apply_lore_mutes, resolve_lore_mentions

                entry_ids = resolve_lore_mentions(nce, mentions)
            reason = str(ext.get("reason") or ext.get("content") or "").strip()
            if not reason and mentions:
                reason = "; ".join(str(m) for m in mentions if str(m).strip())
            if entry_ids and persist_changes:
                from engine.nce.session_overrides import apply_lore_mutes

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
            try:
                mins = int(ext.get("minutes_passed") or 0)
            except (TypeError, ValueError):
                mins = 0
            if mins <= 0:
                ext["committed"] = False
                ext["flag"] = "invalid_time_skip"
                results.append(ext)
                return None
            if _explicit_time_skip_already_applied(context):
                # Live turn already advanced the clock; keep extract for ledger notes only.
                ext["committed"] = False
                ext["flag"] = "already_applied_inline"
                results.append(ext)
                return None
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            # Clock advances are mechanical — trust extractor minutes when clear.
            ext["minutes_passed"] = mins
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

            if _attribute_is_restated(ext, entity_state):
                ext["committed"] = False
                ext["flag"] = "attr_restated"
                results.append(ext)
                return None

            if str(ext.get("attribute") or "").strip() == "location.current":
                try:
                    move_turn = int(context.get("_explicit_location_move_turn"))
                    turn_no = int(context.get("turn_count") or 0)
                except (TypeError, ValueError):
                    move_turn = None
                    turn_no = -1
                if move_turn is not None and move_turn == turn_no:
                    ext["committed"] = False
                    ext["flag"] = "scene_already_committed"
                    results.append(ext)
                    return None

            if _location_extract_is_interior(ext, context):
                ext["committed"] = False
                ext["flag"] = "location_interior"
                results.append(ext)
                return None

            if _player_location_ungrounded(ext, context, message):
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
    }
