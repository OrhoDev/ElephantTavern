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

_NARRATION_QUALITY_MAX_ATTEMPTS = 3
_NARRATION_MAX_TOKENS_CAP = 16384
_NARRATION_TOKEN_BUMP = 2048
_NARRATION_JSON_REPAIR_SUFFIX = (
    "\n\n[REPAIR: Your last reply was not valid narrator JSON. "
    "Return ONE JSON object only with keys narration and dialogue. "
    "Use [[Dn:Speaker]] markers in narration and matching dialogue rows "
    "(id, speaker, text). No prose-only paragraphs, fences, or XML tags.]"
)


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
            from engine.narration_panels.narration_stream import (
                DialogueFilledEvent,
                NarrationTextEvent,
                StreamPhaseEvent,
            )
            from engine.llm_router import set_stream_status_emit
            from engine.llm_router.structured_output import (
                document_to_legacy_text as legacy_from_doc,
                stream_structured_narration,
            )

            await self._emit_stream_event(
                "meta",
                turn=int(tc.context.get("turn_count", 0)) + 1,
                user_input=tc.user_input,
            )
            set_stream_status_emit(
                lambda payload: self._emit_stream_event(
                    str(payload.get("type") or "status"),
                    **{k: v for k, v in payload.items() if k != "type"},
                )
            )

            async def _on_event(event) -> None:
                # Stream narration prose only. Dialogue chunks as `Name: "…"` made the
                # UI look like it cut off, then restarted as KP dialogue panels on
                # sync_complete. Final panels carry dialogue cleanly.
                if isinstance(event, NarrationTextEvent):
                    text = str(event.text or "")
                    if text:
                        await self._emit_stream_event("chunk", text=text)
                elif isinstance(event, StreamPhaseEvent):
                    await self._emit_stream_event(
                        "stream_phase",
                        phase=str(event.phase or "").strip() or "dialogue",
                    )
                elif isinstance(event, DialogueFilledEvent):
                    return

            try:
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
            finally:
                set_stream_status_emit(None)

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
        from engine.narration_panels.schemas import validate_narration_document
        from engine.narration_panels.splice import splice_narration_and_dialogue

        tc = self.tc
        doc = dict(doc)
        extra_dropped = doc.pop("dropped_dialogue", None)
        active_roster = tc.context.get("characters") or []
        validated, err = validate_narration_document(doc, active_roster=active_roster)
        if validated is not None:
            doc = validated
        else:
            tc.diagnostics.setdefault("narration_structured", {})["validate_warning"] = err
            from engine.narration_panels.normalize_document import (
                normalize_structured_narration_document,
            )
            from engine.narration_panels.schemas import (
                MARKER_RE,
                narration_contains_legacy_dialogue_lines,
            )

            raw_n = str(doc.get("narration") or "")
            if narration_contains_legacy_dialogue_lines(raw_n) or MARKER_RE.search(raw_n):
                doc = normalize_structured_narration_document(doc, active_roster=active_roster)
            if not str(doc.get("narration") or "").strip() and not (doc.get("dialogue") or []):
                return
        dropped = doc.pop("dropped_dialogue", None) or extra_dropped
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
        from engine.pipeline.narration import _strip_auxiliary_narrator_tags

        tc = self.tc
        tc.final_output = suppress_defeated_dialogue(tc.final_output, tc.context)
        tc.final_output = _strip_auxiliary_narrator_tags(tc.final_output or "")

    def _clamp_narration_output_length(self) -> None:
        """Hard cap display prose at session tier (no quality retry loop)."""
        from engine.narration_pacing import narration_max_chars, truncate_prose_to_max_chars
        from engine.pipeline.narration import _strip_auxiliary_narrator_tags

        tc = self.tc
        max_len = narration_max_chars(tc.context)
        prose = _strip_auxiliary_narrator_tags(str(tc.final_output or ""))
        if len(prose) > max_len:
            tc.diagnostics["narration_clamped"] = {
                "from_chars": len(prose),
                "max_chars": max_len,
            }
            prose = truncate_prose_to_max_chars(prose, max_len)
        tc.final_output = prose
        if tc.narration_document and isinstance(tc.narration_document, dict):
            from engine.narration_panels.splice import (
                format_narration_document_as_legacy_text,
                splice_narration_and_dialogue,
            )

            doc = dict(tc.narration_document)
            narr = _strip_auxiliary_narrator_tags(str(doc.get("narration") or ""))
            if len(narr) > max_len:
                narr = truncate_prose_to_max_chars(narr, max_len)
            doc["narration"] = narr
            tc.narration_document = doc
            tc.narration_segments = splice_narration_and_dialogue(
                doc["narration"], doc.get("dialogue") or []
            )
            tc.final_output = format_narration_document_as_legacy_text(doc)

    def _clear_narration_attempt_state(self) -> None:
        tc = self.tc
        tc.narration_document = None
        tc.narration_segments = None
        tc.diagnostics.pop("narration_structured", None)

    def _apply_narration_extract_from_response(self) -> dict:
        """Set ``tc.final_output`` from response / structured document; return parse diag."""
        tc = self.tc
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
        from engine.pipeline.narration import _strip_auxiliary_narrator_tags

        tc.final_output = _strip_auxiliary_narrator_tags(str(tc.final_output or ""))
        return narration_parse if isinstance(narration_parse, dict) else {}

    def _structured_narration_adopted(self) -> bool:
        tc = self.tc
        if tc.narration_document is not None:
            return True
        diag = tc.diagnostics.get("narration_structured")
        if isinstance(diag, dict) and str(diag.get("mode") or "").strip() in (
            "structured",
            "repair_fallback",
        ):
            return bool(tc.narration_segments)
        return False

    async def _narrator_with_quality_gate(
        self,
        prompt: str,
        system: str,
        nar_kw: dict,
        nar_max_i: int,
    ) -> tuple[bool, str]:
        """Call narrator with trunc + quality retries; return (accepted, fail_reason)."""
        from engine.narration_panels.repair import narrator_json_looks_truncated
        from engine.narration_quality import narration_turn_acceptance

        tc = self.tc
        nar_kw_attempt = dict(nar_kw)
        quality_retries: list[dict] = []
        fail_reason = "inadequate_narration"
        prev_fail_reason = ""
        prompt_attempt = prompt

        for quality_attempt in range(_NARRATION_QUALITY_MAX_ATTEMPTS):
            if quality_attempt > 0:
                await self._emit_stream_event("stream_clear")
                await self._emit_stream_event(
                    "stream_phase",
                    phase="retry",
                    message="Rewriting narration…",
                )
                self._clear_narration_attempt_state()
                prompt_attempt = prompt
                if prev_fail_reason == "missing_structured_json":
                    prompt_attempt = f"{prompt}{_NARRATION_JSON_REPAIR_SUFFIX}"
                old_max = int(nar_kw_attempt.get("max_tokens") or nar_max_i)
                new_max = min(_NARRATION_MAX_TOKENS_CAP, old_max + _NARRATION_TOKEN_BUMP)
                if new_max > old_max:
                    nar_kw_attempt["max_tokens"] = new_max
                    nar_max_i = new_max

            use_structured = bool(nar_kw_attempt.get("json_schema"))
            for trunc_attempt in range(2):
                tc.response, tc.status = await self._narrator_llm_call(
                    prompt_attempt,
                    system,
                    nar_kw_attempt,
                )
                if tc.diagnostics.get("stream_interrupted"):
                    tc.diagnostics["narration_quality_retries"] = quality_retries
                    return False, "stream_interrupted"
                if (
                    trunc_attempt == 0
                    and use_structured
                    and not _is_provider_error_text(tc.response)
                ):
                    if narrator_json_looks_truncated(tc.response):
                        old_max = int(nar_kw_attempt.get("max_tokens") or nar_max_i)
                        new_max = min(_NARRATION_MAX_TOKENS_CAP, old_max + _NARRATION_TOKEN_BUMP)
                        if new_max > old_max:
                            tc.diagnostics["narration_truncation_retry"] = {
                                "from": old_max,
                                "to": new_max,
                            }
                            nar_kw_attempt["max_tokens"] = new_max
                            nar_max_i = new_max
                            self._clear_narration_attempt_state()
                            continue
                break

            narration_parse = self._apply_narration_extract_from_response()
            self._clamp_narration_output_length()
            from engine.narration_pacing import narration_uses_json_schema

            needs_json = narration_uses_json_schema(tc.context)
            if needs_json and not self._structured_narration_adopted():
                if quality_attempt < _NARRATION_QUALITY_MAX_ATTEMPTS - 1:
                    prev_fail_reason = "missing_structured_json"
                    quality_retries.append(
                        {
                            "attempt": quality_attempt + 1,
                            "reason": "missing_structured_json",
                            "max_tokens": int(nar_kw_attempt.get("max_tokens") or nar_max_i),
                        }
                    )
                    continue
                tc.diagnostics["narration_prose_fallback"] = True

            structured_diag = tc.diagnostics.get("narration_structured")
            structured_diag = structured_diag if isinstance(structured_diag, dict) else None
            ok, reason = narration_turn_acceptance(
                tc.context,
                final_output=tc.final_output,
                raw_response=str(tc.response or ""),
                parse_diag=narration_parse,
                structured_diag=structured_diag,
            )
            if ok:
                if quality_retries:
                    tc.diagnostics["narration_quality_retries"] = quality_retries
                return True, ""

            fail_reason = reason or "inadequate_narration"
            prev_fail_reason = fail_reason
            quality_retries.append(
                {
                    "attempt": quality_attempt + 1,
                    "reason": fail_reason,
                    "max_tokens": int(nar_kw_attempt.get("max_tokens") or nar_max_i),
                }
            )

        tc.diagnostics["narration_quality_retries"] = quality_retries
        return False, fail_reason

    def _narration_stage_fail(self, fail_reason: str) -> None:
        tc = self.tc
        narration_parse = tc.diagnostics.get("narration_parse")
        narration_parse = narration_parse if isinstance(narration_parse, dict) else {}
        raw_response = str(tc.response or "").strip()
        reason = str(fail_reason or "inadequate_narration").strip()

        if reason == "stream_interrupted":
            tc.diagnostics["narration_failed"] = {"reason": reason}
            tc.result = {
                "error": "Narration was cut off; the turn was not saved.",
                "diagnostics": tc.diagnostics,
            }
            tc.early_exit = True
            return

        if reason == "provider_error":
            detail = str(narration_parse.get("raw") or raw_response or "").strip()
            if len(detail) > 1200:
                detail = detail[:1199].rstrip() + "…"
            msg = detail if detail else (
                "Narrator provider error. Try Regenerate, or check Models & API keys."
            )
        elif reason == "empty_narration":
            msg = (
                "Narrator returned empty output. Try Regenerate, or check Models & API keys."
            )
        else:
            msg = (
                "Narrator did not produce a complete turn. "
                "Try Regenerate, or check Models & API keys."
            )
        tc.diagnostics["narration_failed"] = {"reason": reason}
        tc.result = {"error": msg, "diagnostics": tc.diagnostics}
        tc.early_exit = True

    async def _stage_llm_narration(self):
        tc = self.tc
        te = tc.context.get("token_economy") or {}
        inf = tc.context.get("inference") or {}
        api_key_ov = tc.context.get("groq_api_key_override")
        from engine.narration_pacing import resolve_narrator_max_tokens

        _nar_chain = (tc.routing_config or {}).get("narrator")
        _assign_max = None
        if _nar_chain is not None:
            try:
                _assign_max = int(_nar_chain.primary().max_tokens)
            except (AttributeError, TypeError, ValueError):
                _assign_max = None
        nar_max_i = resolve_narrator_max_tokens(tc.context, assignment_max=_assign_max)
        top_p_f = float(inf.get("top_p")) if inf.get("top_p") is not None else None
        model_s = str(inf.get("model")).strip() if inf.get("model") else None
        _primary_prov = ""
        _primary_model = ""
        if _nar_chain is not None:
            try:
                _primary = _nar_chain.primary()
                _primary_prov = str(_primary.provider or "")
                _primary_model = str(_primary.model or "")
            except (AttributeError, TypeError):
                pass
        from engine.narration_pacing import resolve_narrator_output_mode

        tc.context["_narration_output_mode"] = resolve_narrator_output_mode(tc.context)
        tc.diagnostics["narration_output_mode"] = tc.context["_narration_output_mode"]
        from engine.context import compile_system_prompt, user_character_label_for_prompt

        tc.context["system"] = compile_system_prompt(
            tc.tier,
            user_character_label_for_prompt(tc.context),
            tc.context,
            te,
        )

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
            from engine.narration_pacing import narration_uses_json_schema

            if narration_uses_json_schema(tc.context):
                kw.update(narrator_structured_kwargs(tc.context.get("characters") or [], context=tc.context))
            if te.get("enable_prefix_cache") is not None:
                kw["enable_prefix_cache"] = bool(te.get("enable_prefix_cache"))
            if str(_primary_prov or "").strip().lower() == "openrouter":
                samp = tc.sampling or {}
                for key in ("narration_repetition_penalty", "repetition_penalty"):
                    if samp.get(key) is not None:
                        kw["repetition_penalty"] = float(samp[key])
                        break
                if "repetition_penalty" not in kw and kw.get("frequency_penalty") is None:
                    kw["repetition_penalty"] = 1.05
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
            accepted, fail_reason = await self._narrator_with_quality_gate(
                failure_prompt,
                tc.context["system"],
                _nar_router_kw(fail_temp),
                nar_max_i,
            )
            tc.diagnostics["narrator_llm_ms"] = int((time.monotonic() - t_llm) * 1000)
            tc.narration_prompt = failure_prompt
            if not accepted:
                self._narration_stage_fail(fail_reason)
                return
        else:
            force_few_shot = bool(tc.context.get("_force_narration_few_shot"))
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

            from engine.narration_pacing import clamp_narration_temperature

            _nar_raw = (
                tc.sampling.get("narration_temperature")
                if tc.sampling and tc.sampling.get("narration_temperature") is not None
                else inf.get("narration_temperature", 0.75)
            )
            nar_temp = clamp_narration_temperature(_nar_raw)
            nar_kw = _nar_router_kw(nar_temp)
            use_few_shot = force_few_shot or not te.get("skip_narration_few_shot")
            # World examples.json entries are format guides, not alternate scenarios.
            # Never pass world_raw XML — always validate against roster / opening.
            few_shot_source = "none"
            if use_few_shot:
                from engine.narration_panels.few_shot import resolve_narrator_few_shot

                custom_opening = bool(str(tc.context.get("starting_scenario") or "").strip())
                converted = resolve_narrator_few_shot(
                    None,
                    tier=tc.tier,
                    roster=tc.context.get("characters") or [],
                    force_reprime=force_few_shot,
                    custom_starting_scenario=custom_opening,
                    structured_json=bool(nar_kw.get("json_schema")),
                    light=bool(te.get("light_dialogue_contract"))
                    or bool(te.get("compact_narration_system")),
                )
                if converted:
                    few_shot_source = str(converted.pop("_source", "world") or "world")
                    nar_kw["few_shot"] = converted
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
            accepted, fail_reason = await self._narrator_with_quality_gate(
                tc.narration_prompt,
                tc.context["system"],
                nar_kw,
                nar_max_i,
            )
            tc.diagnostics["narrator_llm_ms"] = int((time.monotonic() - t_llm) * 1000)
            if not accepted:
                self._narration_stage_fail(fail_reason)
                return

        tc.diagnostics["narration_prompt"] = tc.narration_prompt
        tc.diagnostics["raw_response"] = tc.response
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
            "style_steering": _extract_tag_block(np, "style_steering"),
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

        from engine.location.narrator_scene import resolve_and_apply_narrator_scene

        resolve_and_apply_narrator_scene(
            tc.context,
            narration_document=tc.narration_document,
            raw_response=str(tc.response or ""),
            turn_events=tc.turn_events,
            diagnostics=tc.diagnostics,
        )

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

        tc.final_output = re.sub(r"\[SYS_COMMAND:\s*.*?\]", "", tc.final_output)
        tc.final_output = re.sub(
            r"/(?:damage|heal|spawn|condition|dead)\s+[^\n<\[]+",
            "",
            tc.final_output,
        ).strip()
        tc.final_output = sanitize_kinetic_narration(tc.final_output)
        self._apply_narration_safety_filters()

