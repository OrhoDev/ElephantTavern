"""Referee, NPC intent, and pre-narration sync-math stages."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional, Tuple

from engine import code_referee
from engine import llm_debug
from engine.chat import is_combat_move
from engine.combat_state import sync_incapacitation_from_hp
from engine.context import (
    build_decision_prompt,
    compile_system_prompt,
    format_npc_decisions_for_narrator,
    get_active_character,
    get_decision_system_prompt,
    normalize_intent_plan,
    user_character_label_for_prompt,
)
from engine.hard_rules import (
    UNVERIFIED_VERDICT,
    collect_hard_rules,
    evaluate_triggered_hard_rules,
    format_hard_rules_block,
)
from engine.llm_router import ask as llm_ask
from engine.memory_store import push_state_to_db, world_id_from_context
from engine.pipeline.dpr import (
    _apply_dpr_to_context,
    _should_skip_intent,
    _should_skip_referee,
)
from engine.pipeline.turn import _rules_character_entity_ids, _rules_world_entity_id
from engine.rule_compiler import (
    backfill_uncompiled,
    select_triggered_rules,
    uncompiled_rule_ids,
)


class RefereeStages:
    """Validation prep, parallel referee/intent, decision LLM, and sync math."""

    async def _prep_validation_context(self) -> tuple[bool, str]:
        """Sync prep for referee/intent (no LLM). Returns (skip_referee, reason)."""
        tc = self.tc
        tc.context.setdefault("total_prompt_tokens", 0)
        tc.context.setdefault("total_completion_tokens", 0)

        from engine.context.prompt_system import _load_budget
        from engine.model_context import apply_context_window_pack

        _budget = _load_budget()
        apply_context_window_pack(
            tc.context,
            global_char_cap=int(getattr(_budget, "prompt_total_max_chars", 24000) or 24000)
            if _budget is not None
            else 24000,
        )

        user_char_val = get_active_character(tc.context, tc.context['user_character'])
        if user_char_val:
            user_techs = user_char_val.get("base_techniques", []) + user_char_val.get("state", {}).get("unlocked_techniques", [])
            if user_techs:
                tc.user_tech_summary = "Mundane strikes allowed. Named techniques: " + ", ".join(user_techs)
            else:
                tc.user_tech_summary = "Mundane strikes (punch, kick, grab, shove). No named techniques."
        else:
            tc.user_tech_summary = "None"

        code_block = code_referee.evaluate(tc.context, user_char_val)
        if code_block:
            tc.rule_violation = code_block
            tc.verdict = code_block.get("reason") or "blocked"
            tc.diagnostics["code_referee"] = code_block
            tc.result = self._build_rule_blocked_turn()
            tc.early_exit = True
            return True, "code_referee_block"

        te = tc.context.get("token_economy") or {}
        world_eid = _rules_world_entity_id(tc)
        char_entity_ids = _rules_character_entity_ids(tc)
        all_hard_rules = collect_hard_rules(world_eid, char_entity_ids)
        # Only rules whose compiled vocabulary appears in the action reach the referee.
        # Uncompiled rules always match, so the gate can never skip a rule it has not read.
        triggered_rules = select_triggered_rules(all_hard_rules, tc.user_input)
        backfill_uncompiled(all_hard_rules)
        hard_rules_block = format_hard_rules_block(triggered_rules)
        # The referee is skippable and only sees triggered rules; the narrator writes NPC
        # actions the gate never inspected, so it gets the full active set.
        from engine.hard_rules import (
            filter_hard_rules_for_narrator_scene,
            format_hard_rules_narrator_block,
        )

        roster_names = [
            str(c.get("name") or "")
            for c in (tc.context.get("characters") or [])
            if isinstance(c, dict) and c.get("name")
        ]
        narrator_rules = filter_hard_rules_for_narrator_scene(
            all_hard_rules,
            user_input=tc.user_input,
            roster_names=roster_names,
            scene=str(tc.context.get("scene") or ""),
        )
        tc.context["hard_rules_narrator_block"] = format_hard_rules_narrator_block(
            narrator_rules,
            triggered_ids=[r.get("id") for r in triggered_rules],
        )
        tc.diagnostics["hard_rule_gate"] = {
            "active": len(all_hard_rules),
            "triggered": len(triggered_rules),
            "uncompiled": len(uncompiled_rule_ids(all_hard_rules)),
            "narrator_injected": bool(tc.context.get("hard_rules_narrator_block")),
        }

        code_violation = evaluate_triggered_hard_rules(
            tc.context,
            triggered_rules,
            user_input=tc.user_input,
            tech_name=tc.tech_name,
            is_combat=bool(tc.is_combat),
            catalog=getattr(tc.state, "techniques_catalog", None),
        )
        if code_violation:
            tc.rule_violation = code_violation
            tc.verdict = "INVALID_RULE"
            tc.diagnostics["hard_rule_code_gate"] = dict(code_violation)

        tc.tier = _apply_dpr_to_context(tc)["tier"]
        if tc.is_combat:
            tc.context["_combat_technique_turn"] = True

        # Pre-narration referee LLM is retired; hard rules ride narrator + analyst.
        skip_ref, ref_reason = _should_skip_referee(tc, hard_rules_block)
        tc.diagnostics["referee_skip"] = {"skipped": skip_ref, "reason": ref_reason}
        if not tc.rule_violation:
            tc.verdict = "VALID"
            tc.rule_violation = None
            raw_verdict = "VALID"
        else:
            raw_verdict = "INVALID_RULE"

        tc.context["system"] = compile_system_prompt(
            tc.tier, user_character_label_for_prompt(tc.context), tc.context, te
        )

        tc.diagnostics.update({
            "command_mode": False,
            "user_input": tc.user_input,
            "tier": tc.tier,
            "validation_verdict": tc.verdict,
            "validation_prompt": "",
            "referee_hard_rules_block": hard_rules_block if hard_rules_block else None,
            "validation_raw_response": raw_verdict,
            "validation_tokens": {"prompt": 0, "completion": 0},
            "user_tech_summary": tc.user_tech_summary,
            "turn_count_before": tc.context.get("turn_count", 0),
            "system_prompt": tc.context.get("system", ""),
            "prompt_blocks": {},
            "token_economy": {
                "preset": te.get("preset"),
                "skip_validation_llm": bool(te.get("skip_validation_llm")),
                "compact_narration_system": bool(te.get("compact_narration_system")),
                "context_pack": te.get("_context_pack"),
            },
            "_referee_world_rules_str": None,
            "_referee_hard_rules_block": hard_rules_block,
        })
        if tc.sampling:
            tc.diagnostics["sampling"] = dict(tc.sampling)
        return skip_ref, ref_reason

    def _resolve_unverified_referee(
        self, hard_rules_block: str
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        """
        Decide what an unusable referee response means.

        With hard rules active the turn is blocked: silently passing would let a world's
        rules lapse exactly when the referee is unreachable. Without hard rules the
        referee only judges mechanical plausibility, so play continues and the gap is
        recorded in diagnostics instead.
        """
        tc = self.tc
        tc.diagnostics["referee_unverified"] = True
        if not (hard_rules_block or "").strip():
            return "VALID", None
        return UNVERIFIED_VERDICT, {
            "blocked": True,
            "reason": "referee_unavailable",
            "rule": "",
            "message": (
                "The rules referee could not be reached, and this world has active hard "
                "rules. The action was not resolved. Try again in a moment."
            ),
        }

    async def _stage_parallel_referee_intent(self) -> None:
        """Run NPC intent LLM when needed (pre-narration referee LLM removed)."""
        tc = self.tc
        skip_intent, intent_reason = _should_skip_intent(tc)
        tc.diagnostics["intent_skip"] = {"skipped": skip_intent, "reason": intent_reason}

        if not skip_intent:
            await self._stage_llm_decision()
        else:
            llm_debug.record_stage_skip("intent", intent_reason)
        await self._stage_goal_moves()
        from engine.local_pace import local_model

        telling = self._stage_secret_telling(ran_planner=not skip_intent, reason=intent_reason)
        if local_model("analyst", tc.routing_config):  # a model on this machine answers one at a time
            await self._stage_skill_roll()
            await telling
        else:
            await asyncio.gather(self._stage_skill_roll(), telling)
        llm_debug.record_stage_skip(
            "referee",
            (tc.diagnostics.get("referee_skip") or {}).get("reason", "narrator_enforced"),
        )

    async def _stage_goal_moves(self) -> None:
        """After ``/pass``: this reply should already know what others got done meanwhile.

        Time that passes inside a reply is handled behind that turn, where nobody waits.
        """
        from engine.goal_moves import moves_due, move_goals
        from engine.storylines import moves as storylines

        tc = self.tc

        async def _one(name: str, due: Any, move: Any) -> None:
            try:
                if not due(tc.context):
                    return
                t0 = time.monotonic()
                report = await asyncio.wait_for(asyncio.to_thread(move, tc.context, wait=8.0), 10.0)
                tc.diagnostics[name] = {**report, "ms": int((time.monotonic() - t0) * 1000)}
            except Exception as exc:  # the reply matters more
                tc.diagnostics[name] = {"moved": 0, "error": type(exc).__name__}

        # Side by side: the reply waits for both.
        await asyncio.gather(
            _one("goal_moves", moves_due, move_goals),
            _one("storylines", storylines.moves_due, storylines.move_storylines),
        )

    async def _stage_skill_roll(self) -> None:
        from engine.continuation import is_continuation_turn
        from engine.skill_rolls import KEPT_ROLL_KEY, ROLL_KEY, decide_roll

        tc = self.tc
        if tc.is_combat or is_continuation_turn(tc.context):
            tc.context.pop(ROLL_KEY, None)
            tc.context.pop(KEPT_ROLL_KEY, None)
            return
        t0 = time.monotonic()
        report = await decide_roll(
            tc.context, tc.user_input, forced=tc.roll_forced, level=tc.roll_level, routing_config=tc.routing_config
        )
        if report["asked"]:
            tc.turn_p_tokens += report.get("prompt_tokens", 0)
            tc.turn_c_tokens += report.get("completion_tokens", 0)
        if report.get("message"):
            tc.diagnostics["skill_roll"] = {**report, "ms": int((time.monotonic() - t0) * 1000)}

    async def _stage_secret_telling(self, *, ran_planner: bool, reason: str) -> None:
        """The planner can let somebody tell a secret. Where it does not run, ask that one question."""
        from engine.secret_telling import decide_telling
        from engine.secrets import TELLING_NOW_KEY

        tc = self.tc
        tc.context.pop(TELLING_NOW_KEY, None)
        if ran_planner or reason in ("continuation_turn", "systems_npc_intent_off"):
            return
        t0 = time.monotonic()
        report = await decide_telling(tc.context, tc.user_input, routing_config=tc.routing_config)
        if report["asked"]:
            tc.turn_p_tokens += report.get("prompt_tokens", 0)
            tc.turn_c_tokens += report.get("completion_tokens", 0)
            tc.diagnostics["secret_telling"] = {**report, "ms": int((time.monotonic() - t0) * 1000)}

    async def _stage_llm_decision(self):
        tc = self.tc
        t0 = time.monotonic()
        from engine.model_context import task_completion_tokens

        te = tc.context.get("token_economy") or {}
        inf = tc.context.get("inference") or {}
        api_key_ov = tc.context.get("groq_api_key_override")
        dec_max_i = min(
            int(te.get("decision_max_tokens") or 768),
            task_completion_tokens("intent"),
        )
        
        top_p_raw = inf.get("top_p")
        top_p_f = float(top_p_raw) if top_p_raw is not None else None

        ask_kw = {}
        if tc.sampling:
            if tc.sampling.get("seed") is not None: ask_kw["seed"] = tc.sampling["seed"]
            if tc.sampling.get("frequency_penalty") is not None: ask_kw["frequency_penalty"] = tc.sampling["frequency_penalty"]
            if tc.sampling.get("presence_penalty") is not None: ask_kw["presence_penalty"] = tc.sampling["presence_penalty"]
            if tc.sampling.get("reasoning_effort") is not None:
                ask_kw["reasoning_effort"] = tc.sampling["reasoning_effort"]

        decision_prompt = build_decision_prompt(tc.context, tc.user_input)
        tc.diagnostics["decision_prompt"] = decision_prompt
        
        if decision_prompt.strip():
            dec_temp = float(tc.sampling.get("decision_temperature") if tc.sampling and tc.sampling.get("decision_temperature") is not None else inf.get("decision_temperature", 0.15))

            router_kw: dict = {
                "temperature": dec_temp,
                "max_tokens": dec_max_i,
                **ask_kw,
            }
            top_p_val = None
            if tc.sampling and tc.sampling.get("top_p") is not None:
                top_p_val = float(tc.sampling["top_p"])
            elif top_p_f is not None:
                top_p_val = top_p_f
            if top_p_val is not None:
                router_kw["top_p"] = top_p_val
            # Intent uses its routing assignment. inference.model is one shared
            # field and must not replace the intent model (or the narrator's).
            if api_key_ov:
                router_kw["api_key"] = api_key_ov

            from engine.intent_plan import (
                acting_npc_specs,
                intent_structured_kwargs_v2,
                parse_intent_output_v2,
            )

            actors = acting_npc_specs(tc.context)
            router_kw.update(intent_structured_kwargs_v2(actors))
            raw, p, c, status = await llm_ask(
                "intent",
                decision_prompt,
                system=get_decision_system_prompt(),
                routing_config=tc.routing_config,
                **router_kw,
            )
            tc.turn_p_tokens += p
            tc.turn_c_tokens += c
            tc.npc_decisions_raw = raw

            try:
                parsed, parse_kind, issues = parse_intent_output_v2(raw, actors=actors)
                tc.diagnostics["intent_parse"] = parse_kind
                if issues:
                    tc.diagnostics["intent_validation"] = {"dropped": issues}
                if not parsed:
                    raise ValueError("empty intent plan")
                normalize_intent_plan(parsed)
                tc.parsed_decisions = parsed
                self._apply_npc_technique_rules(parsed)
                from engine.secrets import apply_intent_discloses

                unlocked = apply_intent_discloses(tc.context, parsed)
                if unlocked:
                    tc.diagnostics["secret_discloses"] = unlocked
                tc.npc_decisions = format_npc_decisions_for_narrator(parsed)
            except Exception:
                tc.diagnostics["intent_parse"] = tc.diagnostics.get("intent_parse") or "failed"
                tc.turn_events.append({"type": "system", "text": "SYSTEM WARNING: Decision Engine malformed. Defaulting to passive."})
                # Parse failure is not an NPC choice. An invented hold would be
                # stored as intent and applied like a real decision.
                tc.npc_decisions = ""
                if tc.diagnostics.get("intent_parse") == "failed":
                    tc.parsed_decisions = None

        
        tc.diagnostics["npc_decisions_raw"] = tc.npc_decisions_raw
        tc.diagnostics["npc_decisions_parsed"] = tc.parsed_decisions
        tc.diagnostics["intent_llm_ms"] = int((time.monotonic() - t0) * 1000)

    def _apply_npc_technique_rules(self, parsed: dict) -> None:
        """Charge planned NPC technique uses under the player's rules.

        A use the NPC may not make is replaced with a physical abort instead of
        being silently paid for, so the narrator never dramatizes a move the
        mechanics refused. Invented Title-Case technique names that are not in
        the catalog are aborted the same way (no repertoire dumps in prose).
        """
        tc = self.tc
        from engine.technique_mechanics import (
            NPC_TECHNIQUE_ABORT_ACTION,
            claimed_named_technique,
            commit_technique_use,
            lookup_technique_entry,
            snapshot_technique_charge_state,
        )

        catalog = getattr(tc.state, "techniques_catalog", None)
        rejected: List[Dict[str, str]] = []
        from engine.intent_plan import acting_npc_specs
        from engine.combat_state import is_defeated
        from engine.context import is_session_player

        eligible_chars = [
            character
            for character in (tc.context.get("characters") or [])
            if isinstance(character, dict)
            and not is_session_player(character, tc.context)
            and not is_defeated(character)
        ]
        actor_chars = {
            spec["actor_id"].lower(): character
            for spec, character in zip(acting_npc_specs(tc.context), eligible_chars)
        }

        action_rows = (parsed or {}).get("actions") if isinstance(parsed, dict) else None
        if isinstance(action_rows, list):
            decisions = [
                (
                    str(row.get("actor_name") or row.get("actor_id") or "").strip(),
                    row,
                )
                for row in action_rows
                if isinstance(row, dict)
            ]
        else:
            decisions = [
                (str(npc_name), decision)
                for npc_name, decision in (parsed or {}).items()
                if npc_name != "environment_event" and isinstance(decision, dict)
            ]

        for npc_name, decision in decisions:
            if not npc_name:
                continue
            action = str(decision.get("action") or "").strip()
            if not action:
                continue
            actor_id = str(decision.get("actor_id") or "").strip().lower()
            npc_char = actor_chars.get(actor_id) if actor_id else None
            if npc_char is None:
                # Legacy name-keyed migration output has no actor_id.
                npc_char = get_active_character(tc.context, npc_name)
            if not npc_char:
                continue
            npc_is_combat, npc_tech = is_combat_move(action, tc.context)
            if not npc_is_combat or not npc_tech:
                claimed = claimed_named_technique(action)
                if not claimed:
                    continue
                # Invented or uncatalogued named move — abort without charging.
                if lookup_technique_entry(claimed, catalog):
                    # Catalogued but is_combat_move missed it; try charging by claim.
                    npc_tech = claimed
                else:
                    decision["action"] = NPC_TECHNIQUE_ABORT_ACTION
                    decision.pop("beat", None)
                    decision["blocked_technique"] = claimed
                    rejected.append({
                        "npc": str(npc_name),
                        "technique": claimed,
                        "reason": "unknown_technique",
                    })
                    continue

            from engine.pipeline.turn_combat import npc_technique_already_charged

            if npc_technique_already_charged(tc, npc_char, npc_tech, catalog):
                continue

            tc.technique_charge_snapshots.append(
                (npc_char, snapshot_technique_charge_state(npc_char))
            )
            ok, blocker = commit_technique_use(
                npc_char,
                npc_tech,
                tc.state.config,
                catalog=catalog,
                turn_events=tc.turn_events,
            )
            if ok:
                continue

            decision["action"] = NPC_TECHNIQUE_ABORT_ACTION
            decision.pop("beat", None)
            decision["blocked_technique"] = npc_tech
            rejected.append({
                "npc": str(npc_name),
                "technique": str(npc_tech),
                "reason": str(blocker or "blocked"),
            })

        if rejected:
            tc.diagnostics["npc_technique_rejections"] = rejected

    async def _stage_sync_math(self):
        tc = self.tc
        _mem_sid = (tc.context.get("memory_session_id") or "").strip()
        turn_num = tc.context.get("turn_count", 0)
        defer_db_push = bool(self.defer_analyst)
        for char in tc.context["characters"]:
            sync_incapacitation_from_hp(char)
            if push_state_to_db and not defer_db_push:
                try:
                    wid = world_id_from_context(tc.context)
                except ValueError:
                    continue
                await asyncio.to_thread(
                    push_state_to_db,
                    char,
                    session_id=_mem_sid,
                    turn_number=turn_num,
                    world_id=wid,
                )
