"""Narrator LLM/stream helpers and narration stage."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import List

from engine import llm_debug
from engine.chat import _extract_section_after, _extract_tag_block, normalize_sys_command
from engine.combat_state import (
    strip_defeated_from_narration_document,
    suppress_defeated_dialogue,
)
from engine.context import build_prompt, sanitize_kinetic_narration
from engine.llm_router import ask as llm_ask, ask_stream as llm_ask_stream
from engine.pipeline.narration import _extract_narration_from_response, _is_provider_error_text


class NarrationStages:
    """Narrator stream helpers and `_stage_llm_narration`."""

    async def _emit_stream_event(self, event_type: str, **payload) -> None:
        if self.stream_events is None:
            return
        await self.stream_events.put({"type": event_type, **payload})

    async def _narrator_llm_call(self, prompt: str, system: str, nar_kw: dict) -> tuple[str, str]:
        """Call narrator task; stream narration/dialogue events or token deltas when streaming."""
        tc = self.tc
        active_roster = tc.context.get("characters") or []
        use_structured = bool(nar_kw.get("json_schema"))

        if self.stream_events is not None and use_structured:
            from engine.narration_panels.dispatch import on_stream_event, segment_to_panel
            from engine.narration_panels.narration_stream import (
                DialogueFilledEvent,
                MarkerEvent,
                NarrationTextEvent,
            )
            from engine.llm_router.structured_output import (
                document_to_legacy_text as legacy_from_doc,
                stream_structured_narration,
            )

            await self._emit_stream_event(
                "meta",
                turn=int(tc.context.get("turn_count", 0)) + 1,
                user_input=tc.user_input,
            )

            stream_panels: list[dict] = []

            async def _on_event(event) -> None:
                on_stream_event(event, panels=stream_panels)
                if isinstance(event, NarrationTextEvent):
                    text = str(event.text or "")
                    if not text:
                        return
                    if stream_panels and stream_panels[-1].get("type") == "narration":
                        await self._emit_stream_event(
                            "narration_delta",
                            text=text,
                            panel=stream_panels[-1],
                        )
                    else:
                        panel = {"type": "narration", "text": text}
                        stream_panels.append(panel)
                        await self._emit_stream_event("narration_delta", text=text, panel=panel)
                elif isinstance(event, MarkerEvent):
                    panel = segment_to_panel(
                        {
                            "type": "dialogue",
                            "speaker": event.speaker_hint,
                            "text": "",
                            "id": event.id,
                            "placeholder": True,
                        }
                    )
                    stream_panels.append(panel)
                    await self._emit_stream_event(
                        "marker",
                        id=event.id,
                        speaker_hint=event.speaker_hint,
                        panel=panel,
                    )
                elif isinstance(event, DialogueFilledEvent):
                    panel = None
                    for p in stream_panels:
                        if p.get("id") == event.id and p.get("type") == "dialogue":
                            p["speaker"] = event.speaker
                            p["text"] = event.text
                            p.pop("placeholder", None)
                            panel = p
                            break
                    if panel is None:
                        panel = segment_to_panel(
                            {
                                "type": "dialogue",
                                "speaker": event.speaker,
                                "text": event.text,
                                "id": event.id,
                            }
                        )
                        stream_panels.append(panel)
                    await self._emit_stream_event(
                        "dialogue_fill",
                        id=event.id,
                        speaker=event.speaker,
                        text=event.text,
                        panel=panel,
                    )

            doc, raw = await stream_structured_narration(
                task="narrator",
                prompt=prompt,
                system=system,
                active_roster=active_roster,
                on_event=_on_event,
                routing_config=tc.routing_config,
                diagnostics=tc.diagnostics,
                **nar_kw,
            )

            from engine.llm_router import (
                estimate_prompt_tokens,
                estimate_token_count,
                get_last_llm_route,
            )
            from engine.narration_panels.repair import (
                extract_narration_text_fallback,
                salvage_narration_document,
            )

            p_tok = estimate_prompt_tokens(prompt, system, nar_kw.get("few_shot"))
            c_tok = max(1, estimate_token_count(raw))
            tc.turn_p_tokens += p_tok
            tc.turn_c_tokens += c_tok
            try:
                route = get_last_llm_route() or {}
                llm_debug.record_llm_response(
                    "narrator",
                    raw,
                    p_tok,
                    c_tok,
                    provider=route.get("provider", ""),
                    model=route.get("model", ""),
                    skipped=list(route.get("skipped") or []),
                    failed=list(route.get("failed") or []),
                    fallback_used=bool(route.get("fallback_used")),
                )
            except Exception:
                pass

            if doc:
                self._adopt_narration_document(doc, "structured")
                return legacy_from_doc(tc.narration_document) or "", ""

            doc = salvage_narration_document(raw, active_roster=active_roster)
            if doc:
                self._adopt_narration_document(doc, "repair_fallback")
                return legacy_from_doc(tc.narration_document) or "", ""
            tc.diagnostics["narration_structured"] = {
                "mode": "repair_fallback",
                "dialogue_count": 0,
            }
            return extract_narration_text_fallback(raw, active_roster=active_roster), ""

        if self.stream_events is not None and not use_structured:
            await self._emit_stream_event(
                "meta",
                turn=int(tc.context.get("turn_count", 0)) + 1,
                user_input=tc.user_input,
            )
            chunks: list[str] = []
            stream_broken = False
            async for piece in llm_ask_stream(
                "narrator",
                prompt,
                system=system,
                routing_config=tc.routing_config,
                diagnostics=tc.diagnostics,
                **nar_kw,
            ):
                text = str(piece or "")
                if not text:
                    continue
                if text.startswith("[All providers failed") or text.startswith("API Error:") or text.startswith("[Stream Error:"):
                    stream_broken = True
                    break
                chunks.append(text)
                await self._emit_stream_event("chunk", text=text)
            if not stream_broken and chunks:
                full = "".join(chunks)
                from engine.llm_router import (
                    estimate_prompt_tokens,
                    estimate_token_count,
                    get_last_llm_route,
                    get_last_stream_usage,
                )

                stream_p, stream_c = get_last_stream_usage()
                few_shot = nar_kw.get("few_shot")
                p_tok = stream_p or estimate_prompt_tokens(prompt, system, few_shot)
                c_tok = stream_c or max(1, estimate_token_count(full))
                tc.turn_p_tokens += p_tok
                tc.turn_c_tokens += c_tok
                try:
                    route = get_last_llm_route() or {}
                    llm_debug.record_llm_response(
                        "narrator",
                        full,
                        p_tok,
                        c_tok,
                        provider=route.get("provider", ""),
                        model=route.get("model", ""),
                        skipped=list(route.get("skipped") or []),
                        failed=list(route.get("failed") or []),
                        fallback_used=bool(route.get("fallback_used")),
                    )
                except Exception:
                    pass
                return full, ""

        tc.response, p, c, tc.status = await llm_ask(
            "narrator",
            prompt,
            system=system,
            routing_config=tc.routing_config,
            **nar_kw,
        )
        tc.turn_p_tokens += p
        tc.turn_c_tokens += c
        if use_structured:
            from engine.llm_router.structured_output import parse_narration_response
            from engine.narration_panels.repair import salvage_narration_document

            doc = parse_narration_response(tc.response, active_roster=active_roster)
            if doc:
                self._adopt_narration_document(doc, "structured")
            elif not _is_provider_error_text(tc.response):
                doc = salvage_narration_document(tc.response, active_roster=active_roster)
                if doc:
                    self._adopt_narration_document(doc, "repair_fallback")
        return tc.response, tc.status

    def _adopt_narration_document(self, doc: dict, mode: str) -> None:
        """Make a validated narrator document the turn's narration (panels + legacy text)."""
        from engine.narration_panels.splice import splice_narration_and_dialogue

        tc = self.tc
        doc = dict(doc)
        dropped = doc.pop("dropped_dialogue", None)
        doc = strip_defeated_from_narration_document(doc, tc.context)
        tc.narration_document = dict(doc)
        tc.narration_segments = splice_narration_and_dialogue(
            doc["narration"], doc.get("dialogue") or []
        )
        diag = {"mode": mode, "dialogue_count": len(doc.get("dialogue") or [])}
        if dropped:
            diag["dropped_dialogue"] = dropped
        tc.diagnostics["narration_structured"] = diag

    def _apply_narration_safety_filters(self):
        tc = self.tc
        tc.final_output = suppress_defeated_dialogue(tc.final_output, tc.context)


    async def _stage_llm_narration(self):
        tc = self.tc
        te = tc.context.get("token_economy") or {}
        inf = tc.context.get("inference") or {}
        api_key_ov = tc.context.get("groq_api_key_override")
        nar_max_i = int(te.get("narration_max_tokens") or 1024)
        
        top_p_f = float(inf.get("top_p")) if inf.get("top_p") is not None else None
        model_s = str(inf.get("model")).strip() if inf.get("model") else None

        ask_kw = {}
        if tc.sampling:
            if tc.sampling.get("seed") is not None: ask_kw["seed"] = tc.sampling["seed"]
            if tc.sampling.get("frequency_penalty") is not None: ask_kw["frequency_penalty"] = tc.sampling["frequency_penalty"]
            if tc.sampling.get("presence_penalty") is not None: ask_kw["presence_penalty"] = tc.sampling["presence_penalty"]
            if tc.sampling.get("reasoning_effort") is not None:
                ask_kw["reasoning_effort"] = tc.sampling["reasoning_effort"]

        def _nar_router_kw(temp: float) -> dict:
            kw: dict = {"temperature": temp, "max_tokens": nar_max_i, **ask_kw}
            top_p_val = None
            if tc.sampling and tc.sampling.get("top_p") is not None:
                top_p_val = float(tc.sampling["top_p"])
            elif top_p_f is not None:
                top_p_val = top_p_f
            if top_p_val is not None:
                kw["top_p"] = top_p_val
            if model_s:
                kw["model"] = model_s
            if api_key_ov:
                kw["api_key"] = api_key_ov
            from engine.llm_router.structured_output import narrator_structured_kwargs
            from engine.narration_panels.schemas import structured_narration_enabled

            if structured_narration_enabled(tc.context):
                kw.update(narrator_structured_kwargs(tc.context.get("characters") or []))
            if te.get("enable_prefix_cache") is not None:
                kw["enable_prefix_cache"] = bool(te.get("enable_prefix_cache"))
            return kw

        if "INVALID" in tc.verdict.upper():
            t_prompt = time.monotonic()
            failure_prompt = await asyncio.to_thread(
                build_prompt, tc.context, tc.user_input, tier=tc.tier
            ) + f"\n[INSTRUCTION]: The user's action is mechanically impossible. Narrate the attempt and failure only. Technical reason: {tc.verdict}"
            tc.diagnostics["narration_prompt_assembly_ms"] = int((time.monotonic() - t_prompt) * 1000)
            tc.diagnostics["prompt_build_ms"] = dict(tc.context.get("_prompt_build_ms") or {})
            tc.diagnostics["nce_intent_prefetch"] = dict(tc.context.get("_last_intent_prefetch_debug") or {})
            tc.diagnostics["nce_muted_entries"] = dict(tc.context.get("nce_muted_entries") or {})
            fail_temp = float(tc.sampling.get("failure_temperature") if tc.sampling and tc.sampling.get("failure_temperature") is not None else inf.get("failure_temperature", 0.25))

            t_llm = time.monotonic()
            tc.response, tc.status = await self._narrator_llm_call(
                failure_prompt,
                tc.context["system"],
                _nar_router_kw(fail_temp),
            )
            tc.diagnostics["narrator_llm_ms"] = int((time.monotonic() - t_llm) * 1000)
            tc.narration_prompt = failure_prompt
        else:
            few_shot = None
            force_few_shot = bool(tc.context.get("_force_narration_few_shot"))
            if force_few_shot or not te.get("skip_narration_few_shot"):
                few_shot = tc.state.examples.get(tc.tier)
                if not few_shot and tc.tier == "tier3":
                    few_shot = tc.state.examples.get("downtime")
                if force_few_shot and not few_shot:
                    few_shot = tc.state.examples.get("social") or tc.state.examples.get("downtime")
            tc.diagnostics["narration_repetition_reprime"] = force_few_shot
            t_prompt = time.monotonic()
            tc.narration_prompt = await asyncio.to_thread(
                build_prompt,
                tc.context,
                tc.user_input,
                npc_decisions=tc.npc_decisions,
                tier=tc.tier,
            )
            tc.diagnostics["narration_prompt_assembly_ms"] = int((time.monotonic() - t_prompt) * 1000)
            tc.diagnostics["injected_state"] = tc.context.get("_last_injected_state", {})
            tc.diagnostics["prompt_build_ms"] = dict(tc.context.get("_prompt_build_ms") or {})
            tc.diagnostics["nce_intent_prefetch"] = dict(tc.context.get("_last_intent_prefetch_debug") or {})
            tc.diagnostics["nce_muted_entries"] = dict(tc.context.get("nce_muted_entries") or {})

            nar_temp = float(tc.sampling.get("narration_temperature") if tc.sampling and tc.sampling.get("narration_temperature") is not None else inf.get("narration_temperature", 0.35))
            nar_kw = _nar_router_kw(nar_temp)
            use_few_shot = force_few_shot or not te.get("skip_narration_few_shot")
            # Repetition reprime needs format/pacing only. World examples.json
            # vignettes (e.g. Scott-late Sex Bob-Omb) must not override a custom
            # starting_scenario or off-roster cast.
            prefer_generic = bool(force_few_shot)
            few_shot_source = "none"
            if use_few_shot and nar_kw.get("json_schema"):
                from engine.llm_router.structured_output import narration_few_shot_from_world_entry

                converted = narration_few_shot_from_world_entry(
                    None if prefer_generic else few_shot,
                    tier=tc.tier,
                    roster=tc.context.get("characters") or [],
                    allow_generic_fallback=force_few_shot,
                    prefer_generic=prefer_generic,
                )
                if converted:
                    few_shot_source = str(converted.pop("_source", "world") or "world")
                    nar_kw["few_shot"] = converted
            elif use_few_shot and few_shot is not None and not prefer_generic:
                nar_kw["few_shot"] = few_shot
                few_shot_source = "world_raw"
            fs = nar_kw.get("few_shot")
            scenario_prev = " ".join(
                str(tc.context.get("starting_scenario") or "").split()
            ).strip()
            if len(scenario_prev) > 160:
                scenario_prev = scenario_prev[:159] + "…"
            tc.diagnostics["starting_scenario_preview"] = scenario_prev
            if isinstance(fs, dict):
                def _fs_preview(val, n=180):
                    s = " ".join(str(val or "").split()).strip()
                    return s if len(s) <= n else s[: n - 1] + "…"

                tc.diagnostics["narration_few_shot"] = {
                    "used": True,
                    "reprime": bool(force_few_shot),
                    "source": few_shot_source,
                    "input_preview": _fs_preview(fs.get("input")),
                    "output_preview": _fs_preview(fs.get("output"), 240),
                }
            else:
                tc.diagnostics["narration_few_shot"] = {
                    "used": False,
                    "reprime": bool(force_few_shot),
                    "source": few_shot_source,
                }
            t_llm = time.monotonic()
            tc.response, tc.status = await self._narrator_llm_call(
                tc.narration_prompt,
                tc.context["system"],
                nar_kw,
            )
            tc.diagnostics["narrator_llm_ms"] = int((time.monotonic() - t_llm) * 1000)

        tc.diagnostics["narration_prompt"] = tc.narration_prompt
        tc.diagnostics["raw_response"] = tc.response
        if tc.diagnostics.get("stream_interrupted"):
            tc.diagnostics["narration_failed"] = {"reason": "stream_interrupted"}
            tc.result = {
                "error": "Narration was cut off; the turn was not saved.",
                "diagnostics": tc.diagnostics,
            }
            tc.early_exit = True
            return
        tc.diagnostics["retrieval"] = tc.context.get("_last_retrieval_debug", {})
        tc.diagnostics["nce"] = tc.context.get("_last_nce_debug", {})
        tc.diagnostics["dialogue_bank"] = tc.context.get("_last_dialogue_bank_debug", {})
        tc.diagnostics["referenced_entities"] = tc.context.get("_last_referenced_entities_debug", {})
        np = tc.narration_prompt
        tc.diagnostics["prompt_blocks"] = {
            "context_manifest": _extract_tag_block(np, "context_manifest"),
            "world_context": _extract_tag_block(np, "world_context"),
            "logic_constraints": _extract_tag_block(np, "logic_constraints"),
            "session_snapshot": _extract_tag_block(np, "session_snapshot"),
            "dynamic_entity_state": _extract_section_after(np, "[2] DYNAMIC ENTITY STATE"),
            "active_entities": _extract_tag_block(np, "active_entities"),
            "referenced_entities": _extract_tag_block(np, "referenced_entities"),
            "player_feedback": _extract_tag_block(np, "player_feedback"),
            "history": _extract_tag_block(np, "history"),
            "user_action": _extract_tag_block(np, "user_action"),
            "turn_frame": _extract_tag_block(np, "turn_frame"),
            "resolved_npc_actions": _extract_tag_block(np, "resolved_npc_actions"),
            "ensemble_examples": _extract_tag_block(np, "ensemble_examples"),
            "memory_context": _extract_tag_block(np, "memory_context"),
            "recall_context": _extract_tag_block(np, "recall_context"),
            "immediate_lore": _extract_tag_block(np, "immediate_lore"),
        }
        tc.diagnostics["memory_retrieval"] = tc.context.get("_last_memory_retrieval_debug", {})
        tc.diagnostics["recall"] = tc.context.get("_last_recall_debug", {})
        tc.diagnostics["waterfall"] = tc.context.get("_last_waterfall_debug", {})
        tc.diagnostics["prompt_budget"] = tc.context.get("_last_prompt_budget_debug", {})
        if tc.context.get("_waterfall_error"):
            tc.diagnostics["waterfall_error"] = tc.context["_waterfall_error"]

        tc.context["total_prompt_tokens"] += tc.turn_p_tokens
        tc.context["total_completion_tokens"] += tc.turn_c_tokens
        tc.diagnostics["token_totals_this_turn"] = {"prompt": tc.turn_p_tokens, "completion": tc.turn_c_tokens}
        tc.diagnostics["token_totals_session"] = {
            "prompt": tc.context["total_prompt_tokens"],
            "completion": tc.context["total_completion_tokens"],
        }
        if tc.status:
            from engine.prompt_prefix_cache import parse_cache_status

            _cache_tel = parse_cache_status(tc.status)
            if _cache_tel:
                tc.diagnostics["cache_telemetry"] = _cache_tel

        tc.final_output, narration_parse = _extract_narration_from_response(tc.response)
        if tc.narration_document:
            from engine.narration_panels.splice import format_narration_document_as_legacy_text

            tc.final_output = format_narration_document_as_legacy_text(tc.narration_document)
            narration_parse = {
                "mode": "structured_spliced",
                "dialogue_count": len(tc.narration_document.get("dialogue") or []),
            }
        if narration_parse:
            tc.diagnostics["narration_parse"] = narration_parse

        # Hard-fail empty / provider-failed narration so we never commit a fake turn
        # or run the analyst on placeholder text.
        raw_response = str(tc.response or "").strip()
        fail_reason = None
        if isinstance(narration_parse, dict) and narration_parse.get("error") in (
            "empty_narration",
            "provider_error",
        ):
            fail_reason = str(narration_parse.get("error"))
        elif not str(tc.final_output or "").strip() or str(tc.final_output).strip() == "(No narration block returned.)":
            fail_reason = "empty_narration"
        if fail_reason:
            if fail_reason == "provider_error":
                detail = str((narration_parse or {}).get("raw") or raw_response or "").strip()
                if len(detail) > 1200:
                    detail = detail[:1199].rstrip() + "…"
                msg = detail if detail else (
                    "Narrator provider error. Try Regenerate, or check Models & API keys."
                )
            else:
                msg = (
                    "Narrator returned empty output. Try Regenerate, or check Models & API keys."
                )
            tc.diagnostics["narration_failed"] = {"reason": fail_reason}
            tc.result = {"error": msg, "diagnostics": tc.diagnostics}
            tc.early_exit = True
            return

        scene_update_match = re.search(
            r"<\s*scene_update\b[^>]*>(.*?)</\s*scene_update\s*>",
            tc.response,
            re.DOTALL | re.IGNORECASE,
        )
        music_mood_match = re.search(
            r"<\s*music_mood\b[^>]*>(.*?)</\s*music_mood\s*>",
            tc.response,
            re.DOTALL | re.IGNORECASE,
        )

        tc.music_mood = music_mood_match.group(1).strip() if music_mood_match else "downtime"

        if scene_update_match:
            new_scene = scene_update_match.group(1).strip()
            if new_scene and new_scene.lower() != "none":
                from engine.dm_sandbox import is_character_dm_session

                if is_character_dm_session(tc.context):
                    try:
                        from engine.dm_sandbox import maybe_mint_sandbox_location

                        maybe_mint_sandbox_location(tc.context, new_scene)
                    except Exception:
                        pass
                from engine.location_context import build_location_index, resolve_location_node

                sm = tc.context.get("state_manager")
                index = build_location_index(getattr(sm, "locations", None) or [])
                if not index:
                    tc.context["scene"] = new_scene
                    tc.turn_events.append({"type": "system", "text": f"SCENE SHIFT: {new_scene}"})
                else:
                    node = resolve_location_node(new_scene, index)
                    if node:
                        canonical = str(node.get("name") or node.get("id") or new_scene).strip()
                        tc.context["scene"] = canonical
                        tc.turn_events.append({"type": "system", "text": f"SCENE SHIFT: {canonical}"})

        from engine.turn_numbering import apply_turn_count_after_narration

        turn_log = None
        try:
            from api.state import GAME_SESSION

            turn_log = GAME_SESSION.get("turn_log")
        except ImportError:
            pass
        tc.diagnostics["turn_count_after"] = apply_turn_count_after_narration(
            tc.context,
            sampling=tc.sampling if isinstance(tc.sampling, dict) else None,
            turn_log=turn_log if isinstance(turn_log, list) else None,
        )

        from engine.vitals_apply import is_allowed_narrator_ghost

        sys_command_matches = re.findall(r"\[SYS_COMMAND:\s*(.*?)\]", tc.response)
        rogue_matches = re.findall(r"(/(?:damage|heal)\s+[0-9a-zA-Z_: \-]+)", tc.response)
        pending: List[str] = []
        for cmd in list(set(sys_command_matches + rogue_matches)):
            clean_cmd = normalize_sys_command(cmd.strip(' .,"\''))
            if not is_allowed_narrator_ghost(clean_cmd):
                continue
            if clean_cmd.startswith("/damage") and " 0 " in clean_cmd:
                continue
            if re.match(r"^/stat\s+ce\s+0\s+", clean_cmd, re.I):
                continue
            if clean_cmd:
                pending.append(clean_cmd)
        tc.pending_ghost_commands = pending

        tc.final_output = re.sub(r"\[SYS_COMMAND:\s*.*?\]", "", tc.final_output)
        tc.final_output = re.sub(r"/(?:damage|heal|spawn|condition|dead)\s+[^\n<\[]+", "", tc.final_output).strip()
        tc.final_output = sanitize_kinetic_narration(tc.final_output)
        self._apply_narration_safety_filters()

        if tc.final_output and not (tc.context.get("style_sample") or "").strip():
            _sents = re.split(r"(?<=[.!?])\s+", tc.final_output.strip())
            tc.context["style_sample"] = " ".join(_sents[:3]).strip()[:1200]

