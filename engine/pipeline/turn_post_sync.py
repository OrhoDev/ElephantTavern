"""Post-narration sync, analyst setup, occupancy leave, and result assembly."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

from engine import llm_debug
from engine.analyst import execute_analyst_pipeline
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
from engine.skill_rolls import ROLL_KEY, roll_line

logger = logging.getLogger("engine.pipeline.turn")


def append_technique_used_event(tc, event_log: list, turn_num: int) -> None:
    """Record a committed technique on the actor who paid for it."""
    directive = tc.diagnostics.get("technique_directive") if isinstance(tc.diagnostics, dict) else None
    stamp = __import__("datetime").datetime.now().isoformat()
    if (
        isinstance(directive, dict)
        and directive.get("committed")
        and str(directive.get("tech") or "").strip()
    ):
        event_log.append({
            "turn": turn_num,
            "type": "technique_used",
            "character": str(directive.get("npc") or ""),
            "detail": str(directive.get("tech") or ""),
            "timestamp": stamp,
        })
        return
    if tc.is_combat:
        event_log.append({
            "turn": turn_num,
            "type": "technique_used",
            "character": tc.context["user_character"],
            "detail": tc.tech_name,
            "timestamp": stamp,
        })


def apply_analyst_usage_to_turn_totals(tc, usage: Optional[Dict[str, Any]]) -> None:
    """Fold analyst usage into the turn counters and republish the snapshots.

    Narration records ``token_totals_this_turn`` before the analyst runs.
    Leaving that snapshot in place makes later readers treat analyst tokens
    as if they were already inside the narrator total.
    """
    usage = usage if isinstance(usage, dict) else {}
    narr_p = int(tc.turn_p_tokens or 0)
    narr_c = int(tc.turn_c_tokens or 0)
    a_p = int(usage.get("prompt_tokens") or 0)
    a_c = int(usage.get("completion_tokens") or 0)
    if usage:
        tc.diagnostics["analyst_tokens"] = usage
    if a_p or a_c:
        tc.turn_p_tokens = narr_p + a_p
        tc.turn_c_tokens = narr_c + a_c
        ctx = tc.context if isinstance(tc.context, dict) else None
        if ctx is not None:
            ctx["total_prompt_tokens"] = int(ctx.get("total_prompt_tokens") or 0) + a_p
            ctx["total_completion_tokens"] = int(ctx.get("total_completion_tokens") or 0) + a_c
    ctx = tc.context if isinstance(tc.context, dict) else {}
    total_p = int(tc.turn_p_tokens or 0)
    total_c = int(tc.turn_c_tokens or 0)
    tc.diagnostics["token_totals_narrator"] = {"prompt": narr_p, "completion": narr_c}
    tc.diagnostics["token_totals_this_turn"] = {"prompt": total_p, "completion": total_c}
    tc.diagnostics["token_totals_session"] = {
        "prompt": int(ctx.get("total_prompt_tokens") or 0),
        "completion": int(ctx.get("total_completion_tokens") or 0),
    }
    tc.diagnostics["turn_tokens"] = {
        "prompt": total_p,
        "completion": total_c,
        "total": total_p + total_c,
    }


def build_turn_panels_from_narration(tc) -> List[Dict[str, Any]]:
    """Build chat panels from accepted narrator output (structured or legacy).

    Continuation turns use the same panel path — only the fake player line is
    suppressed elsewhere. Empty panels would leave wire tags in narration_text.
    """
    from engine.narration_panels import narration_to_panels, panels_from_narration_response

    characters = tc.context.get("characters") or []
    from engine.context import user_character_label_for_prompt

    player_name = user_character_label_for_prompt(tc.context)
    if tc.narration_segments:
        return narration_to_panels("", segments=list(tc.narration_segments))
    if tc.narration_document:
        return narration_to_panels(
            "",
            narration_document=tc.narration_document,
            characters=characters,
        )
    raw = str(tc.final_output or "").strip()
    if raw:
        salvaged = panels_from_narration_response(raw, characters=characters)
        if salvaged:
            return salvaged
        from engine.narration_panels import panels_from_tagged_prose

        tagged = panels_from_tagged_prose(raw, characters=characters)
        if tagged:
            return tagged
    return narration_to_panels(
        raw,
        characters=characters,
        player_name=player_name,
    )


def _mirror_dpr_combat_flag(diagnostics: Optional[Dict[str, Any]], active: bool) -> None:
    """Keep the response DPR snapshot aligned with ``context['combat_active']``."""
    if not isinstance(diagnostics, dict):
        return
    dpr = diagnostics.get("dpr")
    if not isinstance(dpr, dict):
        dpr = {}
        diagnostics["dpr"] = dpr
    dpr["combat_active"] = bool(active)
    dpr["mode"] = "combat" if active else "social"
    dpr["tier"] = "tier2" if active else "tier3"


def sync_post_narration_combat(
    context: Dict[str, Any],
    applied_ops: Optional[List[Dict[str, Any]]],
    *,
    user_input: str = "",
    narration: str = "",
    is_combat_move: bool = False,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> Optional[bool]:
    """Sync sticky combat only after an extract has committed ops.

    The pre-analyst call and the skipped-extract call both pass an empty op
    list. ``turn_peaceful_for_combat_sync`` treats that as a social beat and
    ``_derive_combat_active`` writes ``combat_active`` False before any extract
    exists. Hold the sticky flag until real ops are present. A later sync with
    those ops may still end combat on a peaceful extract.
    """
    ops = [row for row in (applied_ops or []) if isinstance(row, dict)]
    if not ops:
        return None
    from engine.pipeline.dpr import sync_combat_active_after_analyst

    write = sync_combat_active_after_analyst(
        context,
        ops,
        user_input=user_input,
        narration=narration,
        is_combat_move=is_combat_move,
    )
    if write is not None:
        _mirror_dpr_combat_flag(diagnostics, bool(write))
    return write


class PostSyncStages:
    """Post-turn synchronization after narration."""

    async def _stage_post_turn_sync(self):
        from engine.continuation import is_continuation_turn
        from engine.director import apply_social_take, veto_social_take
        from engine.presence import clear_pending_encounter

        tc = self.tc

        stage = tc.context.get("_social_stage")
        raw_take = str(tc.context.get("_social_take_raw") or "none")
        kept_take = veto_social_take(
            raw_take, stage if isinstance(stage, dict) else None
        )
        social_applied = apply_social_take(
            tc.context, kept_take, user_input=tc.user_input
        )
        tc.diagnostics["social_take"] = {
            "raw": raw_take,
            "kept": kept_take,
            "applied": social_applied,
        }
        from engine.systems_view import snapshot_social_stage

        tc.diagnostics["social_stage"] = snapshot_social_stage(
            stage if isinstance(stage, dict) else None
        )
        tc.panels = build_turn_panels_from_narration(tc)
        if self.stream_events is not None:
            await self._emit_stream_event(
                "content_ready",
                narration_text=str(tc.final_output or ""),
                panels=list(tc.panels),
            )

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

        from engine.technique_mechanics import (
            player_unknown_technique_warning,
            technique_rejection_warning,
        )

        catalog = getattr(tc.state, "techniques_catalog", None)
        # Surface technique gates before prose so the soft-fail is obvious.
        unknown_player = str(tc.diagnostics.get("unknown_player_technique") or "").strip()
        if unknown_player:
            tc.turn_events.append({
                "type": "system",
                "text": player_unknown_technique_warning(unknown_player),
            })
        player_rej = tc.diagnostics.get("player_technique_rejection")
        if isinstance(player_rej, dict):
            tc.turn_events.append({
                "type": "system",
                "text": technique_rejection_warning(
                    actor=player_label,
                    technique=str(player_rej.get("tech") or ""),
                    reason=str(player_rej.get("reason") or ""),
                    catalog=catalog if isinstance(catalog, dict) else None,
                ),
            })
        for rej in tc.diagnostics.get("npc_technique_rejections") or []:
            if not isinstance(rej, dict):
                continue
            tc.turn_events.append({
                "type": "system",
                "text": technique_rejection_warning(
                    actor=str(rej.get("npc") or "Someone"),
                    technique=str(rej.get("technique") or ""),
                    reason=str(rej.get("reason") or ""),
                    catalog=catalog if isinstance(catalog, dict) else None,
                ),
            })

        for evt in tc.turn_events:
            if evt.get("type") == "impact" and evt.get("text"):
                continue

        if truth.get("enabled") and not truth.get("ok"):
            bits = [f"{v.get('character', '?')}: matched {v.get('match', '')!r} (state disallows this weapon class)" for v in truth.get("violations", [])]
            tc.turn_events.append({"type": "system", "text": "⚠ GROUNDING CHECK: " + " | ".join(bits)})

        _update_seen_techniques(tc.user_input, tc.context)

        from engine.witness_utils import live_roster_witnesses

        turn_witnesses = live_roster_witnesses(tc.context)
        tc.context["_turn_witnesses"] = turn_witnesses
        # UI prose stays ledger-free. History keeps a closed ledger so the next
        # narrator turn can copy a real close (same idea as speech tags).
        history_narration = str(tc.final_output or "")
        try:
            from engine.narration_panels.ledger_tail import format_closed_ledger

            ledger_tail = format_closed_ledger(tc.context.get("_narrator_ledger"))
        except Exception:
            ledger_tail = ""
        if ledger_tail:
            history_narration = f"{history_narration.rstrip()}\n{ledger_tail}"
        set_pending_turn(
            tc.context,
            "" if is_continuation_turn(tc.context) else tc.user_input,
            history_narration,
            turn_number=tc.context.get("turn_count", 0),
            witnesses=turn_witnesses,
        )
        from engine.context.session_lifecycle import commit_episodic_for_pending_turn

        # Search sees this take now. History still waits for the next player input.
        # A regenerate calls this again and replaces the same turn row.
        commit_episodic_for_pending_turn(tc.context)
        tc.diagnostics["continuation_turn"] = bool(is_continuation_turn(tc.context))

        event_log = tc.context.setdefault("event_log", [])
        turn_num = tc.context["turn_count"]

        append_technique_used_event(tc, event_log, turn_num)
        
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

        from engine.combat.turn_vitals import resolve_and_apply_combat_vitals

        resolve_and_apply_combat_vitals(tc)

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
            },
        )
        from engine.presence.arrival import cast_in_doubt

        cast_doubt = not is_character_dm and cast_in_doubt(
            tc.context, tc.user_input, tc.final_output
        )
        tc.diagnostics["cast_in_doubt"] = cast_doubt
        tc.diagnostics["analyst_material"] = {
            "hit": material_hit,
            "reason": material_reason,
        }
        tc.context["_analyst_material"] = {
            "hit": bool(material_hit),
            "reason": str(material_reason or ""),
        }

        take_is_speech = str(
            (tc.diagnostics.get("social_take") or {}).get("kept") or "none"
        ) == "none"
        social_speech_only = (
            (systems.get("social_stage") is not False)
            and take_is_speech
            and not material_hit
            and not cast_doubt
            and str(tc.context.get("_dpr_mode") or "").lower() == "social"
        )
        skip_analyst, analyst_reason = _should_skip_analyst(
            systems,
            fast_path_eligible=fast_path_eligible,
            material_change=material_hit or cast_doubt,
            continuation_turn=is_continuation_turn(tc.context),
            command_mode=bool(tc.diagnostics.get("command_mode")),
            same_turn_regen=bool(tc.context.get("_analyst_regen")),
            social_speech_only=social_speech_only,
            deferred=bool(self.defer_analyst),
        )
        tc.diagnostics["analyst_skip"] = {"skipped": skip_analyst, "reason": analyst_reason}
        if analyst_reason == "ledger_frozen":
            tc.context["_ledger_frozen"] = True
        elif not skip_analyst:
            tc.context.pop("_ledger_frozen", None)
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

        try:
            tc.context["_turn_user_input"] = tc.user_input
            tc.context["_turn_narration"] = tc.final_output
        except Exception:
            pass
        try:
            from engine.memory_store import sync_world_clock_from_chrono

            await asyncio.to_thread(sync_world_clock_from_chrono, tc.context)
        except Exception as ex:
            tc.diagnostics["world_clock_sync"] = {"error": str(ex)}

        # Empty ops are pre-extract. Do not derive combat_active False yet.
        post_narration_combat = sync_post_narration_combat(
            tc.context,
            [],
            user_input=tc.user_input,
            narration=tc.final_output,
            is_combat_move=bool(tc.is_combat),
            diagnostics=tc.diagnostics,
        )
        tc.diagnostics["combat_sync"] = {"post_narration": post_narration_combat}

        analyst_runnable = (
            execute_analyst_pipeline
            and memory_enabled
            and not skip_analyst
            and ((_mem_sid and not mem_isolated) or run_sandbox_only_analyst)
        )
        ledger = tc.context.get("_narrator_ledger")
        if not isinstance(ledger, dict):
            ledger = {}
        from engine.narration_panels.ledger_repair import (
            REPAIR_MAX_TOKENS,
            REPAIR_TEMPERATURE,
            ledger_repair_reason,
            peel_repair_reply,
            prepare_repaired_ledger,
            repair_prompt,
        )
        from engine.pipeline import llm_ask
        from engine.pipeline.narration import _is_provider_error_text

        repair_reason = ledger_repair_reason(
            ledger,
            tc.user_input,
            roster=tc.context.get("characters"),
            memory_enabled=memory_enabled,
            command_mode=bool(tc.diagnostics.get("command_mode")),
            ledger_frozen=(systems.get("analyst") is False),
            display_rollback=bool(tc.diagnostics.get("ledger_display_rollback")),
        )
        repair_diag = {"attempted": False, "accepted": False, "reason": repair_reason}
        if repair_reason:
            repair_diag["attempted"] = True
            system, prompt = repair_prompt(
                user_input=tc.user_input,
                narration=tc.final_output,
                roster=tc.context.get("characters"),
                ledger=ledger,
            )
            try:
                raw, p_tok, c_tok, _status = await llm_ask(
                    "narrator",
                    prompt,
                    system=system,
                    routing_config=tc.routing_config,
                    temperature=REPAIR_TEMPERATURE,
                    max_tokens=REPAIR_MAX_TOKENS,
                )
            except Exception as ex:
                tc.diagnostics["ledger_repair_error"] = type(ex).__name__
                raw, p_tok, c_tok = "", 0, 0
            tc.turn_p_tokens += int(p_tok or 0)
            tc.turn_c_tokens += int(c_tok or 0)
            repaired = peel_repair_reply(raw, tc.context.get("characters"))
            prepared = None
            # Live narrator status is provider telemetry, not the word "ok".
            if str(raw or "").strip() and not _is_provider_error_text(str(raw or "")):
                prepared = prepare_repaired_ledger(ledger, repaired, tc.context)
            if prepared is not None:
                tc.context["_narrator_ledger"] = prepared
                ledger = prepared
                repair_diag["accepted"] = True
                try:
                    from engine.context.session_lifecycle import (
                        commit_episodic_for_pending_turn,
                    )
                    from engine.narration_panels.ledger_tail import format_closed_ledger

                    pending = tc.context.get("_pending_turn")
                    if isinstance(pending, dict):
                        prose = str(tc.final_output or "").rstrip()
                        tail = format_closed_ledger(prepared)
                        pending["narration"] = f"{prose}\n{tail}" if tail else prose
                        commit_episodic_for_pending_turn(tc.context)
                except Exception:
                    pass
            else:
                repair_diag["reason"] = repair_reason or "rejected"
        tc.diagnostics["ledger_repair"] = repair_diag
        from engine.narration_panels.ledger_tail import ledger_analyst_gate

        gate = ledger_analyst_gate(ledger, analyst_reason)
        if gate == "force":
            tc.context["_ledger_callback"] = (
                "rejected" if int(ledger.get("rejected_form") or 0) else "cut"
            )
        elif gate != "suppress":
            tc.context["_ledger_callback"] = "absent"
        if gate == "suppress":
            from engine.location.resolve import scene_committed_this_turn
            from engine.narration_panels.ledger_commit import commit_narrator_ledger
            from engine.narration_panels.ledger_coverage import (
                ledger_bound_prop,
                ledger_needs_analyst,
                prop_bind_cue,
                unrecorded_sentences,
            )

            line_count = len(ledger.get("rows") or []) + int(ledger.get("rejected_form") or 0)
            try:
                ledger_summary = commit_narrator_ledger(tc.context, ledger)
            except Exception as ex:
                ledger_summary = {
                    "status": "dropped",
                    "applied": 0,
                    "refused": 0,
                    "rejected_form": int(ledger.get("rejected_form") or 0),
                    "error": type(ex).__name__,
                    "committed": [],
                    "lost": line_count,
                }
            ledger_summary = dict(ledger_summary)
            tc.diagnostics["narrator_ledger_ops"] = ledger_summary.pop("ops", [])
            missed = unrecorded_sentences(
                tc.user_input,
                tc.final_output,
                ledger_summary.pop("clues", []),
                saved=ledger_summary.get("committed") or [],
            )
            hold_analyst = analyst_reason in {"ledger_frozen", "command_mode"}
            prop_unbound = prop_bind_cue(tc.user_input, tc.final_output) and not ledger_bound_prop(
                ledger_summary.get("committed") or []
            )
            needs_analyst = (not hold_analyst) and ledger_needs_analyst(
                ledger,
                signal=material_reason,
                missed=missed,
                moved=scene_committed_this_turn(tc.context),
                lost=int(ledger_summary.get("lost") or 0),
                prop_unbound=prop_unbound,
                cast_doubt=cast_doubt,
            )
            ledger_summary["signal"] = material_reason
            ledger_summary["missed"] = len(missed)
            ledger_summary["callback"] = needs_analyst
            tc.diagnostics["ledger_tail"] = ledger_summary
            if needs_analyst:
                tc.context["_ledger_callback"] = "partial"
                analyst_runnable = bool(
                    execute_analyst_pipeline
                    and memory_enabled
                    and ((_mem_sid and not mem_isolated) or run_sandbox_only_analyst)
                )
                tc.diagnostics["llm_stages"]["analyst"] = analyst_runnable
                if analyst_runnable:
                    tc.diagnostics["analyst_skip"] = {
                        "skipped": False,
                        "reason": "ledger_callback",
                    }
            else:
                tc.context.pop("_ledger_callback", None)
                analyst_runnable = False
                tc.diagnostics["analyst_pipeline"] = {
                    "deferred": False,
                    "reason": "ledger_tail",
                    "status": ledger_summary.get("status"),
                }
                tc.diagnostics["llm_stages"]["analyst"] = False
                tc.diagnostics["analyst_skip"] = {
                    "skipped": True,
                    "reason": "ledger_tail",
                }
        elif gate == "force":
            tc.diagnostics["ledger_tail"] = {
                "status": "absent",
                "rejected_form": int(ledger.get("rejected_form") or 0),
            }
            analyst_runnable = bool(
                execute_analyst_pipeline
                and memory_enabled
                and ((_mem_sid and not mem_isolated) or run_sandbox_only_analyst)
            )
            tc.diagnostics["llm_stages"]["analyst"] = analyst_runnable
            if analyst_runnable:
                tc.diagnostics["analyst_skip"] = {"skipped": False, "reason": "ledger_callback"}
        else:
            tc.diagnostics["ledger_tail"] = {
                "status": "dropped" if ledger.get("closed") else "absent",
                "rejected_form": int(ledger.get("rejected_form") or 0),
            }
            # No block: early missed_change already opened the analyst when needed.
        try:
            launch_turn = int(tc.context.get("turn_count") or 0)
        except (TypeError, ValueError):
            launch_turn = 0
        regen_take = bool(tc.context.pop("_analyst_regen", False))
        try:
            stamped = tc.context.get("_analyst_last_turn")
            stamped_turn = int(stamped) if stamped is not None else None
        except (TypeError, ValueError):
            stamped_turn = None
        if analyst_runnable and not regen_take and stamped_turn == launch_turn:
            analyst_runnable = False
            analyst_reason = "analyst_inflight"
            tc.diagnostics["analyst_skip"] = {
                "skipped": True,
                "reason": analyst_reason,
                "last_turn": stamped_turn,
            }
        elif analyst_runnable:
            tc.context["_analyst_last_turn"] = launch_turn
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
                "user_input": tc.user_input,
                "narration": tc.final_output,
                "is_combat_move": bool(tc.is_combat),
                "ledger_callback": str(tc.context.get("_ledger_callback") or ""),
            }
            tc.diagnostics.setdefault("vitals_applied", dict(tc.context.get("_turn_vitals_committed") or {}))
            # Named soft cues must close on the request path when the narrator
            # omitted <scene_update>. Waiting for the deferred worker leaves the
            # HUD / cast / place receipt a full hop behind arrival prose.
            # Analyst location.current still runs later; scene_committed_this_turn
            # prevents a second commit for the same soft cue.
            from engine.location.resolve import close_pending_soft_travel_on_request_path
            from engine.presence.preflight import apply_location_move_to_turn

            scene_tail = close_pending_soft_travel_on_request_path(
                tc.context,
                user_input=str(tc.user_input or ""),
                narration=str(tc.final_output or ""),
                diagnostics=tc.diagnostics,
            )
            move = scene_tail.get("scene_move")
            if isinstance(move, dict) and not move.get("skipped"):
                apply_location_move_to_turn(
                    tc,
                    move,
                    system_location_event=True,
                )
                tc.diagnostics["soft_travel_request_path"] = {
                    "path": scene_tail.get("path"),
                    "label": move.get("label"),
                    "source": move.get("source") or "soft_travel_commit",
                }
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
                from engine.prompt_prefix_cache import merge_analyst_cache_into_diagnostics

                merge_analyst_cache_into_diagnostics(tc.diagnostics, analyst_out)
                if is_character_dm:
                    try:
                        from engine.analyst.finalize import apply_dm_sandbox_analyst_tail

                        tc.diagnostics["sandbox_lore"] = apply_dm_sandbox_analyst_tail(
                            tc.context, list(analyst_out.get("extractions") or [])
                        )
                    except Exception as ex:
                        tc.diagnostics["sandbox_lore"] = {"error": str(ex)}
            except Exception as e:
                tc.diagnostics["analyst_pipeline"] = {"error": str(e)}

            apply_analyst_usage_to_turn_totals(tc, _analyst_usage)

            from engine.analyst.finalize import finalize_analyst_effects
            from engine.presence.preflight import apply_location_move_to_turn

            # Clock sync is sync I/O; keep it off the event loop via to_thread after
            # the shared finalize (which skips clock when sync_clock=False).
            scene_tail = finalize_analyst_effects(
                tc.context,
                analyst_out,
                user_input=str(tc.user_input or ""),
                narration=str(tc.final_output or ""),
                is_combat_move=bool(tc.is_combat),
                diagnostics=tc.diagnostics,
                sync_clock=False,
            )
            move = scene_tail.get("scene_move")
            if isinstance(move, dict) and not move.get("skipped"):
                apply_location_move_to_turn(
                    tc,
                    move,
                    system_location_event=True,
                )
            try:
                from engine.memory_store import sync_world_clock_from_chrono

                await asyncio.to_thread(sync_world_clock_from_chrono, tc.context)
            except Exception as ex:
                tc.diagnostics["world_clock_sync_post_analyst"] = {"error": str(ex)}

        else:
            tc.diagnostics["analyst_pipeline"] = {"skipped": True}
            llm_debug.record_stage_skip("analyst", analyst_reason)
            tc.diagnostics["vitals_applied"] = dict(tc.context.get("_turn_vitals_committed") or {})
            # Skipped extract: same empty-ops hold as the pre-analyst sync.
            sync_post_narration_combat(
                tc.context,
                [],
                user_input=tc.user_input,
                narration=tc.final_output,
                is_combat_move=bool(tc.is_combat),
                diagnostics=tc.diagnostics,
            )
            from engine.location import (
                resolve_scene_after_analyst,
                scene_committed_this_turn,
            )
            from engine.presence.preflight import (
                apply_location_move_to_turn,
                apply_travel_result_to_turn,
                run_travel_occupancy_cycle,
            )

            # Same soft-then-ensure tree as inline/deferred analyst; occupancy
            # remains the skip-only fallback when neither soft nor ensure moved.
            scene_tail = resolve_scene_after_analyst(
                tc.context,
                user_input=str(tc.user_input or ""),
                narration=str(tc.final_output or ""),
                extractions=[],
                diagnostics=tc.diagnostics,
            )
            move = scene_tail.get("scene_move")
            if isinstance(move, dict) and not move.get("skipped"):
                apply_location_move_to_turn(
                    tc,
                    move,
                    system_location_event=True,
                )
            elif not scene_tail.get("soft_travel_finalize") and not scene_committed_this_turn(
                tc.context
            ):
                result = run_travel_occupancy_cycle(
                    tc.context,
                    user_input=tc.user_input,
                    early_drop_locals=False,
                    run_tier_a=False,
                    encounter_if_no_move=False,
                    durable_tier_a=False,
                )
                apply_travel_result_to_turn(tc, result)

        tc.diagnostics["turn_rail"] = build_turn_rail(tc.diagnostics)

        from engine.context.session_hygiene import reconcile_simulation_hygiene

        committed_ops = [
            row
            for row in (
                (tc.diagnostics.get("analyst_pipeline") or {}).get("extractions") or []
            )
            if isinstance(row, dict) and row.get("committed")
        ]
        tc.diagnostics["session_hygiene"] = reconcile_simulation_hygiene(
            tc.context,
            apply=True,
            current_turn={
                "user_input": tc.user_input,
                "narration": tc.final_output,
            },
            applied_ops=committed_ops,
            diagnostics=tc.diagnostics,
        )

        from engine.technique_mechanics import tick_cooldowns

        roster = tc.context.get("characters") if isinstance(tc.context, dict) else None
        for char in roster or []:
            try:
                tick_cooldowns(char, tc.technique_charge_snapshots)
                if not isinstance(char, dict):
                    continue
                state = char.get("state") if isinstance(char.get("state"), dict) else {}
                statuses = state.get("status_effects", {})
                from engine.resource_bars import tick_character_bars
                from engine.status_mechanics import tick_character_statuses
                if isinstance(statuses, dict) and statuses:
                    tick_events = tick_character_statuses(char)
                    for text in tick_events:
                        tc.turn_events.append({"type": "system", "text": text})
                for text in tick_character_bars(char, tc.context):
                    tc.turn_events.append({"type": "system", "text": text})

                if push_state_to_db and ((not mem_isolated) or is_character_dm) and not self.defer_analyst:
                    try:
                        await asyncio.to_thread(
                            push_state_to_db,
                            char,
                            session_id=_mem_sid,
                            turn_number=tc.context.get("turn_count"),
                            world_id=world_id_from_context(tc.context),
                        )
                    except Exception as ex:
                        logger.exception("end-of-turn vitals persist failed")
                        errs = tc.diagnostics.setdefault("vitals_persist_errors", [])
                        if isinstance(errs, list):
                            errs.append(
                                {
                                    "stage": "vitals_push",
                                    "character": str((char or {}).get("name") or ""),
                                    "error": f"{type(ex).__name__}: {ex}",
                                }
                            )
            except Exception:
                logger.exception("end-of-turn character tick failed")

        try:
            _fb_turn = int(tc.context.get("turn_count") or 0)
        except (TypeError, ValueError):
            _fb_turn = None
        tc.context["_feedback_snapshot"] = {
            "user_input": tc.user_input,
            "narration_text": tc.final_output,
            "turn_no": _fb_turn,
        }

        before_time = dict(tc.context.get("chrono") or {})
        after_time = advance_chrono(tc.context, turns=1)
        from engine.chrono.commit import SKIPPED_KEY

        after_time.pop(SKIPPED_KEY, None)  # this reply was told about it
        try:
            from engine.analyst.time_skip import finalize_turn_time_pressure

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

        try:
            from engine.world_events import run_offscreen_events

            tc.diagnostics["world_event"] = run_offscreen_events(
                tc.context,
                user_input=tc.user_input,
            )
        except Exception:
            logger.exception("off-screen event failed")

        from engine.pipeline.turn import derive_music_mood

        tc.music_mood = derive_music_mood(tc.context)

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
            "scene_plan": str(tc.context.get("_scene_plan") or "").strip(),
            "roll_line": roll_line(tc.context.pop(ROLL_KEY, None)),
        }
