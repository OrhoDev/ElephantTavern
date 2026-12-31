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
    material_empty_retry_feedback,
    maybe_inject_player_quoted_secret,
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
from engine.analyst.op_dispatch import (
    DEFAULT_OP_TYPE,
    NON_LLM_VALIDATED_OP_TYPES,
    OP_COMBAT_STATE,
)
from engine.analyst.validate_ops import ValidateCtx, dispatch_validate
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


def _beat_text(context: Any, message: Any) -> str:
    """This beat's own words. ``message`` also carries earlier turns, whose sums are settled."""
    ctx = context if isinstance(context, dict) else {}
    own = f"{ctx.get('_turn_user_input') or ''}\n{ctx.get('_turn_narration') or ''}".strip()
    return own if ctx.get("_turn_narration") else str(message or "")


def _raises_count(row: Dict[str, Any], who: str, attr: str, db_state: Dict[str, Any]) -> bool:
    if not row.get("committed") or str(row.get("entity") or "") != who or str(row.get("attribute") or "") != attr:
        return False
    try:
        return float(row.get("new_value")) > float((db_state.get(who) or {}).get(attr))
    except (TypeError, ValueError):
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
    from engine.witness_utils import filter_extractions_by_witnesses, live_roster_witnesses

    session_id = resolve_memory_event_id(context)
    turn_number = context.get("turn_count", 0)
    dm_firewall = _build_dm_firewall(context)
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = "isolated"

    scene = context.get("scene", "")
    chars = [c["name"] for c in context.get("characters", [])]
    turn_witnesses = live_roster_witnesses(context)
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
        for key, record in (getattr(sm, "characters", {}) or {}).items():
            key_s = str(key).strip()
            shown = str((record.get("name") if isinstance(record, dict) else "") or key_s).strip()
            if shown and key_s.lower() not in scene_keys and shown.lower() not in scene_keys:
                world_roster.append(shown)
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
        extract_debug.get("parse") in {"empty", "rejected"}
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
        extractions,
        turn_witnesses,
        exempt_entities=scene_objects,
        context=context,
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
    # The extractor may report an arrival or a departure, but only with narration it
    # can quote. No regex reads prose for either one.
    from engine.presence.arrival import keep_shown_cast_changes, maybe_inject_scene_arrival

    extractions = keep_shown_cast_changes(extractions, context)
    extractions = maybe_inject_scene_arrival(message, extractions, context)
    extractions = maybe_inject_player_quoted_secret(extractions, context, chars)
    if not extractions and str(extract_debug.get("parse") or "") in {"empty", "rejected"}:
        from engine.session_items import explicit_pickup_extraction

        pickup = explicit_pickup_extraction(str(message or ""), chars)
        if pickup:
            extractions = [pickup]
    from engine.analyst.callback_promises import (
        peel_promise_rows,
        record_callback_promises,
    )

    extractions, promise_rows = peel_promise_rows(list(extractions or []))
    callback_promises = record_callback_promises(context, promise_rows)
    extract_debug["callback_promises"] = {
        "recorded": int(callback_promises.get("recorded") or 0),
        "refused": int(callback_promises.get("refused") or 0),
    }
    context["_last_analyst_extractions"] = list(extractions or [])
    # Keep at most one combat_state; prefer highest confidence.
    combat_states = [e for e in extractions if e.get("type") == OP_COMBAT_STATE]
    if len(combat_states) > 1:
        combat_states.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = combat_states[0]
        extractions = [e for e in extractions if e.get("type") != OP_COMBAT_STATE]
        extractions.insert(0, keep)

    classification = {
        "state_relevant": bool(extractions),
        "confidence": 1.0 if extractions else 0.95,
        "categories": [],
        "source": "extractor",
    }

    recorded_promises = list(callback_promises.get("rows") or [])
    if not extractions:
        parse_kind = str(extract_debug.get("parse") or "")
        if parse_kind in {"invalid_json", "error"}:
            return {
                "status": "error",
                "reason": parse_kind,
                "classification": classification,
                "extract_debug": extract_debug,
                "callback_promises": extract_debug.get("callback_promises"),
            }
        if recorded_promises:
            return {
                "status": "success",
                "extractions": recorded_promises,
                "persist_changes": bool(persist_changes),
                "classification": {
                    "state_relevant": True,
                    "confidence": 1.0,
                    "categories": [],
                    "source": "extractor",
                },
                "ese_ledger": {"applied_ops": [], "archive_overflow": []},
                "vitals_applied": {},
                "extract_debug": extract_debug,
                "callback_promises": callback_promises,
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
                "callback_promises": extract_debug.get("callback_promises"),
            }
        from engine.analyst.validate_ops import sheet_contradiction_notes

        notes = sheet_contradiction_notes(_beat_text(context, message), db_state)
        if notes:
            return {
                "status": "success",
                "extractions": notes,
                "persist_changes": bool(persist_changes),
                "classification": classification,
                "extract_debug": extract_debug,
                "callback_promises": extract_debug.get("callback_promises"),
            }
        return {
            "status": "skipped",
            "reason": "Extractor returned no durable changes.",
            "classification": classification,
            "extract_debug": extract_debug,
            "callback_promises": extract_debug.get("callback_promises"),
        }

    results = []
    vitals_applied: Dict[str, set] = {}

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"

    def _build_validation_targets(rows: List[Dict[str, Any]]):
        bypassed: set[int] = set()
        targets: List[tuple[int, Dict[str, Any]]] = []
        for idx, ext in enumerate(rows):
            ext_type = ext.get("type", DEFAULT_OP_TYPE)
            if ext_type in NON_LLM_VALIDATED_OP_TYPES:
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
        if ext.get("flag") == "witness_blocked":
            ext["committed"] = False
            results.append(ext)
            return None

        if ext.get("flag") == PLAYER_MOOD_OWNED_FLAG or _is_player_owned_mood(ext, context):
            ext["committed"] = False
            ext["flag"] = PLAYER_MOOD_OWNED_FLAG
            results.append(ext)
            return None

        ext_type = ext.get("type", DEFAULT_OP_TYPE)
        dispatch_validate(
            ValidateCtx(
                ext=ext,
                idx=idx,
                results=results,
                context=context,
                persist_changes=persist_changes,
                dm_firewall=dm_firewall,
                world_id=world_id,
                agenda_allowlist=agenda_allowlist,
                char_entities=char_entities,
                session_id=session_id,
                turn_number=turn_number,
                turn_witnesses=turn_witnesses,
                validation_status_for=validation_status_for,
                message=message,
                target_entities=target_entities,
                db_state=db_state,
                place_names=place_names,
                resolve_offcast_arrival_location=_resolve_offcast_arrival_location,
            ),
            ext_type,
        )


    for idx, ext in enumerate(extractions):
        validate_extraction(ext, idx)

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"
    committed_ops = [ext for ext in results if ext.get("committed")]
    from engine.analyst.validate_ops import outsider_bond_notes

    def _covers(stem: str) -> bool:
        for row in committed_ops:
            if not isinstance(row, dict):
                continue
            pred = str(row.get("predicate") or "").strip().lower()
            attr = str(row.get("attribute") or "").strip().lower()
            if pred.startswith(stem) or attr == f"knowledge.{stem}":
                return True
        return False

    player_name = ""
    for char in context.get("characters") or []:
        if isinstance(char, dict) and (char.get("is_player") or str(char.get("type") or "") == "persona"):
            player_name = str(char.get("name") or "").strip()
            break
    if player_name:
        for stem, party in outsider_bond_notes(
            str(context.get("_turn_user_input") or ""),
            list(char_entities.values()),
        ):
            if _covers(stem):
                continue
            note = {
                "type": "attribute",
                "entity": player_name,
                "attribute": f"knowledge.{stem}",
                "new_value": party,
                "confidence": 1.0,
            }
            dispatch_validate(
                ValidateCtx(
                    ext=note,
                    idx=len(results),
                    results=results,
                    context=context,
                    persist_changes=persist_changes,
                    dm_firewall=dm_firewall,
                    world_id=world_id,
                    agenda_allowlist=agenda_allowlist,
                    char_entities=char_entities,
                    session_id=session_id,
                    turn_number=turn_number,
                    turn_witnesses=turn_witnesses,
                    validation_status_for=validation_status_for,
                    message=message,
                    target_entities=target_entities,
                    db_state=db_state,
                    place_names=place_names,
                    resolve_offcast_arrival_location=_resolve_offcast_arrival_location,
                ),
                "attribute",
            )
            if note.get("committed"):
                committed_ops.append(note)
    from engine.analyst.validate_ops import sheet_contradiction_notes

    for contradiction in sheet_contradiction_notes(_beat_text(context, message), db_state):
        attr = str(contradiction.get("attribute") or "")
        who = str(contradiction.get("entity") or "")
        if attr.lower().startswith("inventory."):
            if any(_raises_count(row, who, attr, db_state) for row in results):
                continue  # being handed fifty is not spending fifty
            for row in results:
                if (
                    row.get("committed")
                    and str(row.get("attribute") or "") == attr
                    and str(row.get("entity") or "") == who
                ):
                    row["committed"] = False
                    row["flag"] = "contradiction"
        results.append(contradiction)
    committed_ops = [row for row in results if row.get("committed")]
    if isinstance(context, dict):
        context["_analyst_message"] = str(message or "")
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
    from engine.secrets import seal_invented_secret_leaks

    seal_invented_secret_leaks(context, results, extract_debug)
    if isinstance(ese_out, dict):
        ese_out["archive_overflow"] = archive_overflow
    if persist_changes and session_id and isinstance(ese_out, dict):
        from engine.memory.archive import write_analyst_archive

        write_analyst_archive(int(session_id), int(turn_number or 0), archive_overflow)
    for ent, kinds in (ese_out.get("vitals_applied") or {}).items():
        vitals_applied.setdefault(str(ent).strip().lower(), set()).update(kinds)

    if recorded_promises:
        results = list(results) + recorded_promises
    return {
        "status": "success",
        "extractions": results,
        "persist_changes": bool(persist_changes),
        "classification": classification,
        "ese_ledger": ese_out,
        "callback_promises": callback_promises,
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
