"""Post-narration sync, analyst setup, occupancy leave, and result assembly."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List

from engine import llm_debug
from engine.analyst import execute_analyst_pipeline
from engine.chat import handle_command
from engine.context import (
    _update_seen_techniques,
    advance_chrono,
    set_pending_turn,
    should_surface_time,
    user_character_label_for_prompt,
)
from engine.llm_router import (
    apply_classification_to_diagnostics,
    make_analyst_ask_fns,
    make_classifier_ask_fns,
)
from engine.memory_store import (
    push_state_to_db,
    world_id_from_context,
)
from engine.narration_checks import run_post_narration_checks
from engine.pipeline.dpr import _should_skip_analyst, _turn_has_material_state_signal
from engine.pipeline.turn_rail import build_turn_rail
from engine.play_profile import enable_strict_analyst_runtime

logger = logging.getLogger("engine.pipeline.turn")


def _merge_location_finalize_into_turn(tc, loc_info: Dict[str, Any]) -> None:
    """Apply occupancy finalize diagnostics and turn events onto the turn context."""
    if not isinstance(loc_info, dict):
        return
    fin = loc_info.get("finalize")
    if not isinstance(fin, dict):
        return
    from engine.presence.travel import append_occupancy_turn_events

    departed = fin.get("departed") or []
    if departed:
        tc.diagnostics["encounter_departed"] = list(departed)
    enc = fin.get("encounter")
    if isinstance(enc, dict):
        tc.diagnostics["encounter"] = enc
    append_occupancy_turn_events(tc.turn_events, fin)


class PostSyncStages:
    """Post-turn synchronization after narration."""

    async def _stage_post_turn_sync(self):
        tc = self.tc
        from engine.combat_state.encounter import clear_pending_encounter

        # The arrival has been narrated; the directive must not repeat next turn.
        clear_pending_encounter(tc.context)
        t_sync = time.monotonic()
        await self._stage_sync_math()
        tc.diagnostics["sync_math_ms"] = int((time.monotonic() - t_sync) * 1000)
        rtc_checks = tc.state.config.get("system_runtime", {}).get("post_narration_checks", {})
        from engine.context.runtime import is_session_player

        npc_chars = [
            c for c in (tc.context.get("characters") or [])
            if not is_session_player(c, tc.context)
        ]
        truth = run_post_narration_checks(tc.final_output, npc_chars, rtc_checks)
        tc.diagnostics["truth_checks"] = truth

        player_label = user_character_label_for_prompt(tc.context)
        from engine.continuation import is_continuation_turn

        if is_continuation_turn(tc.context):
            tc.panels = []
        else:
            display_line = str(tc.user_input or "").strip()
            # An OOC-only turn carries no in-character body; the renderers label
            # it from the `ooc` field instead of a sentinel inside the text.
            text = f"{player_label}: {display_line}" if display_line else f"{player_label}:"
            ua = {"type": "user_action", "text": text}
            if tc.ooc_directive:
                ua["ooc"] = tc.ooc_directive
            tc.panels = [ua]

        from engine.narration_panels import narration_to_panels, segments_to_panels

        if tc.narration_segments:
            beat_panels = segments_to_panels(tc.narration_segments)
        elif tc.narration_document:
            beat_panels = narration_to_panels(
                "",
                player_name=player_label,
                characters=tc.context.get("characters") or [],
                narration_document=tc.narration_document,
            )
        else:
            beat_panels = narration_to_panels(
                tc.final_output,
                player_name=player_label,
                characters=tc.context.get("characters") or [],
            )

        from engine.technique_mechanics import (
            player_unknown_technique_warning,
            technique_rejection_warning,
        )

        catalog = getattr(tc.state, "techniques_catalog", None)
        # Surface technique gates before prose so the soft-fail is obvious.
        unknown_player = str(tc.diagnostics.get("unknown_player_technique") or "").strip()
        if unknown_player:
            tc.panels.append({
                "type": "system",
                "subtype": "technique_rejection",
                "text": player_unknown_technique_warning(unknown_player),
            })
        for rej in tc.diagnostics.get("npc_technique_rejections") or []:
            if not isinstance(rej, dict):
                continue
            tc.panels.append({
                "type": "system",
                "subtype": "technique_rejection",
                "text": technique_rejection_warning(
                    actor=str(rej.get("npc") or "Someone"),
                    technique=str(rej.get("technique") or ""),
                    reason=str(rej.get("reason") or ""),
                    catalog=catalog if isinstance(catalog, dict) else None,
                ),
            })

        for panel in beat_panels:
            tc.panels.append(panel)

        for evt in tc.turn_events:
            if evt.get("type") == "impact" and evt.get("text"):
                tc.panels.append({"type": "impact", "text": str(evt["text"])})

        if truth.get("enabled") and not truth.get("ok"):
            bits = [f"{v.get('character', '?')}: matched {v.get('match', '')!r} (state disallows this weapon class)" for v in truth.get("violations", [])]
            tc.panels.append({"type": "system", "text": "⚠ GROUNDING CHECK: " + " | ".join(bits)})

        _update_seen_techniques(tc.user_input, tc.context)

        from engine.witness_utils import witnesses_from_context

        turn_witnesses = witnesses_from_context(tc.context)
        tc.context["_turn_witnesses"] = turn_witnesses
        set_pending_turn(
            tc.context,
            "" if is_continuation_turn(tc.context) else tc.user_input,
            tc.final_output,
            turn_number=tc.context.get("turn_count", 0),
            witnesses=turn_witnesses,
        )
        tc.diagnostics["continuation_turn"] = bool(is_continuation_turn(tc.context))

        event_log = tc.context.setdefault("event_log", [])
        turn_num = tc.context["turn_count"]
        
        if tc.is_combat:
            event_log.append({
                "turn": turn_num, "type": "technique_used", "character": tc.context["user_character"],
                "detail": tc.tech_name, "timestamp": __import__("datetime").datetime.now().isoformat()
            })
        
        for evt in tc.turn_events:
            if evt.get("type") == "impact":
                event_log.append({"turn": turn_num, "type": "combat_impact", "detail": evt["text"], "timestamp": __import__("datetime").datetime.now().isoformat()})
            elif evt.get("type") == "system" and "ummoned" in evt.get("text", "").lower():
                event_log.append({"turn": turn_num, "type": "spawn", "detail": evt["text"], "timestamp": __import__("datetime").datetime.now().isoformat()})

        if truth.get("enabled") and not truth.get("ok"):
            ts = __import__("datetime").datetime.now().isoformat()
            for v in truth.get("violations", []):
                event_log.append({"turn": turn_num, "type": "truth_violation", "detail": f"{v.get('type', 'check')} — {v.get('character', '?')}: {v.get('match', '')}", "timestamp": ts})

        tc.context["event_log"] = event_log[-500:]

        _mem_sid = (tc.context.get("memory_session_id") or "").strip()
        mem_isolated = bool(tc.context.get("memory_isolated"))
        enable_strict_analyst_runtime(tc.context)
        systems = tc.context.get("systems") or {}
        memory_enabled = systems.get("memory", True) is not False
        from engine.dm_sandbox import is_character_dm_session

        is_character_dm = is_character_dm_session(tc.context)
        run_sandbox_only_analyst = mem_isolated and is_character_dm

        fast_path_eligible = bool(
            (tc.diagnostics.get("fast_path") or {}).get("eligible")
        )
        material_hit, material_reason = _turn_has_material_state_signal(
            user_input=tc.user_input,
            narration=tc.final_output,
            context=tc.context,
            diagnostics={
                **tc.diagnostics,
                "npc_decisions": tc.npc_decisions,
                "turn_events": tc.turn_events,
                "pending_ghost_commands": tc.pending_ghost_commands,
            },
        )
        tc.diagnostics["analyst_material"] = {
            "hit": material_hit,
            "reason": material_reason,
        }
        from engine.continuation import is_continuation_turn

        skip_analyst, analyst_reason = _should_skip_analyst(
            systems,
            fast_path_eligible=fast_path_eligible,
            material_change=material_hit,
            continuation_turn=is_continuation_turn(tc.context),
            command_mode=bool(tc.diagnostics.get("command_mode")),
        )
        tc.diagnostics["analyst_skip"] = {"skipped": skip_analyst, "reason": analyst_reason}
        ref_skip = (tc.diagnostics.get("referee_skip") or {}).get("skipped", False)
        intent_skip = (tc.diagnostics.get("intent_skip") or {}).get("skipped", True)
        tc.diagnostics["llm_stages"] = {
            "referee": not ref_skip,
            "intent": not intent_skip,
            "narrator": True,
            "analyst": not skip_analyst,
        }
        tc.diagnostics["turn_tokens"] = {
            "prompt": tc.turn_p_tokens,
            "completion": tc.turn_c_tokens,
            "total": tc.turn_p_tokens + tc.turn_c_tokens,
        }

        # Scene travel and explicit time skips commit on live context before extract
        # so analyst sees stamped scene/roster and redundant location.current can drop.
        try:
            tc.context["_turn_user_input"] = tc.user_input
            tc.context["_turn_narration"] = tc.final_output
            from engine.analyst import apply_explicit_time_skip_to_context

            skip_info = apply_explicit_time_skip_to_context(
                tc.context,
                user_input=tc.user_input,
            )
            if skip_info:
                tc.diagnostics["explicit_time_skip"] = skip_info
        except Exception as ex:
            tc.diagnostics["explicit_time_skip"] = {"error": str(ex)}
        try:
            from engine.memory_store import sync_world_clock_from_chrono

            await asyncio.to_thread(sync_world_clock_from_chrono, tc.context)
        except Exception as ex:
            tc.diagnostics["world_clock_sync"] = {"error": str(ex)}

        from engine.pipeline.dpr import sync_combat_active_after_analyst

        post_narration_combat = sync_combat_active_after_analyst(
            tc.context,
            [],
            user_input=tc.user_input,
            narration=tc.final_output,
            is_combat_move=bool(tc.is_combat),
        )
        tc.diagnostics["combat_sync"] = {"post_narration": post_narration_combat}

        def _apply_narrator_scene_safety_net(*, analyst_committed_location: bool = False) -> None:
            from engine.location_context import try_narrator_scene_safety_net

            sn = try_narrator_scene_safety_net(
                tc.context,
                user_input=tc.user_input,
                narration=tc.final_output,
                analyst_committed_location=analyst_committed_location,
            )
            if sn:
                tc.diagnostics["narrator_scene_sync"] = sn
                if sn.get("label") and not sn.get("skipped"):
                    tc.turn_events.append(
                        {"type": "system", "text": f"Location: {sn.get('label')}"}
                    )
                _merge_location_finalize_into_turn(tc, sn)

        analyst_runnable = (
            execute_analyst_pipeline
            and memory_enabled
            and not skip_analyst
            and ((_mem_sid and not mem_isolated) or run_sandbox_only_analyst)
        )
        if analyst_runnable and self.defer_analyst:
            tc.diagnostics["analyst_pipeline"] = {
                "deferred": True,
                "reason": "queued_background",
            }
            intent_block = (tc.npc_decisions or "").strip()
            player_label = user_character_label_for_prompt(tc.context)
            from engine.message_format import format_analyst_turn_message

            defer_msg = format_analyst_turn_message(
                player_label,
                tc.user_input,
                tc.final_output,
                intent_plan=intent_block,
                context=tc.context,
                diagnostics=tc.diagnostics,
            )
            tc.diagnostics["_deferred_analyst_payload"] = {
                "memory_session_id": _mem_sid,
                "run_sandbox_only": bool(run_sandbox_only_analyst),
                "is_character_dm": bool(is_character_dm),
                "routing_config": tc.routing_config,
                "turn": int(tc.context.get("turn_count") or 0),
                "message": defer_msg,
                "intent_plan": intent_block,
                "pending_ghost_commands": list(tc.pending_ghost_commands or []),
                "user_input": tc.user_input,
                "narration": tc.final_output,
                "is_combat_move": bool(tc.is_combat),
            }
            tc.diagnostics["vitals_applied"] = {}
            tc.diagnostics["ghost_fallback_applied"] = []
            if not tc.diagnostics.get("explicit_location_move"):
                from engine.location_context import apply_explicit_location_move

                loc_post = apply_explicit_location_move(
                    tc.context,
                    user_input=tc.user_input,
                    narration=tc.final_output,
                )
                if loc_post:
                    tc.diagnostics["explicit_location_move"] = loc_post
                    tc.turn_events.append(
                        {"type": "system", "text": f"Location: {loc_post.get('label')}"}
                    )
                    _merge_location_finalize_into_turn(tc, loc_post)
        elif analyst_runnable:
            intent_block = (tc.npc_decisions or "").strip()
            player_label = user_character_label_for_prompt(tc.context)
            from engine.message_format import format_analyst_turn_message

            combined_message = format_analyst_turn_message(
                player_label,
                tc.user_input,
                tc.final_output,
                intent_plan=intent_block,
                context=tc.context,
                diagnostics=tc.diagnostics,
            )
            _routing_cfg = tc.routing_config
            _analyst_usage: Dict[str, Any] = {}
            _routed_ask_fn = make_analyst_ask_fns(_routing_cfg, usage=_analyst_usage)
            _classifier_ask_fn = make_classifier_ask_fns(_routing_cfg, usage=_analyst_usage)
            analyst_out: Dict[str, Any] = {}
            try:
                analyst_out = execute_analyst_pipeline(
                    combined_message,
                    tc.context,
                    _routed_ask_fn,
                    classifier_ask_fn=_classifier_ask_fn,
                    persist_changes=True,
                    intent_plan=intent_block,
                    turn_events=tc.turn_events,
                )
                tc.diagnostics["analyst_pipeline"] = analyst_out
                apply_classification_to_diagnostics(tc.diagnostics, analyst_out)
                if is_character_dm:
                    try:
                        from engine.dm_sandbox import maybe_mint_sandbox_location, maybe_promote_sandbox_lore

                        tc.diagnostics["sandbox_lore"] = maybe_promote_sandbox_lore(
                            tc.context, list(analyst_out.get("extractions") or [])
                        )
                        scene_label = str(tc.context.get("scene") or "").strip()
                        if scene_label:
                            maybe_mint_sandbox_location(tc.context, scene_label)
                    except Exception as ex:
                        tc.diagnostics["sandbox_lore"] = {"error": str(ex)}
            except Exception as e:
                tc.diagnostics["analyst_pipeline"] = {"error": str(e)}

            if _analyst_usage:
                tc.diagnostics["analyst_tokens"] = _analyst_usage
                tc.turn_p_tokens += int(_analyst_usage.get("prompt_tokens") or 0)
                tc.turn_c_tokens += int(_analyst_usage.get("completion_tokens") or 0)

            from engine.ese_apply import apply_ghost_commands_after_analyst

            vitals_map: Dict[str, set] = {}
            for ent, kinds in (analyst_out.get("vitals_applied") or {}).items():
                vitals_map[str(ent).strip().lower()] = set(kinds)
            ghost_applied, vitals_map = apply_ghost_commands_after_analyst(
                tc.pending_ghost_commands or [],
                tc.context,
                vitals_map,
                turn_events=tc.turn_events,
            )
            tc.diagnostics["vitals_applied"] = {k: sorted(v) for k, v in vitals_map.items()}
            tc.diagnostics["ghost_fallback_applied"] = ghost_applied
            sync_combat_active_after_analyst(
                tc.context,
                [e for e in (analyst_out.get("extractions") or []) if e.get("committed")],
                user_input=tc.user_input,
                narration=tc.final_output,
                is_combat_move=bool(tc.is_combat),
            )
            from engine.location_context import extractions_committed_location

            if not extractions_committed_location(analyst_out.get("extractions")):
                _apply_narrator_scene_safety_net(analyst_committed_location=False)
            try:
                from engine.memory_store import sync_world_clock_from_chrono

                await asyncio.to_thread(sync_world_clock_from_chrono, tc.context)
            except Exception as ex:
                tc.diagnostics["world_clock_sync_post_analyst"] = {"error": str(ex)}

        else:
            tc.diagnostics["analyst_pipeline"] = {"skipped": True}
            llm_debug.record_stage_skip("analyst", analyst_reason)
            ghost_applied: List[str] = []
            for cmd in tc.pending_ghost_commands or []:
                handle_command(cmd, tc.context, tc.turn_events)
                ghost_applied.append(cmd)
            tc.diagnostics["vitals_applied"] = {}
            tc.diagnostics["ghost_fallback_applied"] = ghost_applied
            sync_combat_active_after_analyst(
                tc.context,
                [],
                user_input=tc.user_input,
                narration=tc.final_output,
                is_combat_move=bool(tc.is_combat),
            )
            if not tc.diagnostics.get("explicit_location_move"):
                from engine.location_context import apply_tier_a_location_move

                loc_fb = apply_tier_a_location_move(
                    tc.context, user_input=tc.user_input
                )
                if loc_fb:
                    tc.diagnostics["explicit_location_move"] = loc_fb
                    tc.turn_events.append(
                        {
                            "type": "system",
                            "text": f"Location: {loc_fb.get('label')}",
                        }
                    )
                    _merge_location_finalize_into_turn(tc, loc_fb)
            _apply_narrator_scene_safety_net(analyst_committed_location=False)

        tc.diagnostics["turn_rail"] = build_turn_rail(tc.diagnostics)

        from engine.context.session_hygiene import reconcile_simulation_hygiene

        tc.diagnostics["session_hygiene"] = reconcile_simulation_hygiene(
            tc.context,
            apply=True,
            current_turn={
                "user_input": tc.user_input,
                "narration": tc.final_output,
            },
        )

        for char in tc.context["characters"]:
            cds = char["state"].get("cooldowns", {})
            for tech in list(cds.keys()):
                cds[tech] -= 1
                if cds[tech] <= 0: del cds[tech]

            statuses = char["state"].get("status_effects", {})
            from engine.status_mechanics import tick_character_statuses
            if isinstance(statuses, dict) and statuses:
                tick_events = tick_character_statuses(char)
                for text in tick_events:
                    tc.turn_events.append({"type": "system", "text": text})
            
            if push_state_to_db and ((not mem_isolated) or is_character_dm) and not self.defer_analyst:
                await asyncio.to_thread(
                    push_state_to_db,
                    char,
                    session_id=_mem_sid,
                    turn_number=tc.context.get("turn_count"),
                    world_id=world_id_from_context(tc.context),
                )

        tc.context["_feedback_snapshot"] = {"user_input": tc.user_input, "narration_text": tc.final_output}

        before_time = dict(tc.context.get("chrono") or {})
        after_time = advance_chrono(tc.context, turns=1)
        try:
            from engine.analyst_time_skip import finalize_turn_time_pressure

            tc.diagnostics["time_pressure"] = finalize_turn_time_pressure(
                tc.context,
                user_input=tc.user_input,
                narration=tc.final_output,
            )
        except Exception as ex:
            tc.diagnostics["time_pressure"] = {"error": str(ex)}
        chrono_enabled = bool((before_time or {}).get("enabled", False))
        use_time = should_surface_time(tc.user_input, tc.npc_decisions, tc.final_output)
        tc.diagnostics["chrono"] = {
            "in_prompt": chrono_enabled,
            "used_in_turn": use_time,
            "before": before_time,
            "after": dict(after_time or {}),
        }
        
        if use_time or tc.diagnostics.get("explicit_time_skip"):
            hh = int((after_time or {}).get("minutes", 0)) // 60
            mm = int((after_time or {}).get("minutes", 0)) % 60
            tc.turn_events.append({"type": "system", "text": f"Clock: Day {(after_time or {}).get('day', 1)}, {hh:02d}:{mm:02d}"})

        tc.result = {
            "scene": tc.context["scene"],
            "panels": tc.panels,
            "narration_text": tc.final_output,
            "characters": tc.context["characters"],
            "world_state": tc.context["world_state"],
            "music_mood": tc.music_mood,
            "api_status": tc.status if tc.status else "ACTIVE",
            "tokens": f"{tc.turn_p_tokens} P / {tc.turn_c_tokens} C",
            "turn_count": tc.context["turn_count"],
            "event_log": tc.context.get("event_log", []),
            "diagnostics": tc.diagnostics,
            "chrono": tc.context.get("chrono", {}),
            "global_inventory": tc.context.get("global_inventory", []),
        }
