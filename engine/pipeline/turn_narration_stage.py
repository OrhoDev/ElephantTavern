"""Narrator LLM/stream helpers and narration stage."""

from __future__ import annotations

import asyncio
import json
import re
import time

from engine import llm_debug
from engine.chat import _extract_tag_block
from engine.combat_state import (
    strip_defeated_from_narration_document,
    suppress_defeated_dialogue,
)
from engine.context import build_prompt, sanitize_kinetic_narration
from engine.llm_router import EMPTY_REPLY, EMPTY_STREAM, StreamRestart, ask as llm_ask, ask_stream as llm_ask_stream
from engine.pipeline.narration import _extract_narration_from_response, _is_provider_error_text

_NARRATION_QUALITY_MAX_ATTEMPTS = 3
_NARRATION_MAX_TOKENS_CAP = 16384
_NARRATION_TOKEN_BUMP = 2048
_NARRATION_TAGGED_FORMAT_REPAIR_SUFFIX = (
    "\n\n[REPAIR: Put each NPC spoken line inside <Exact Roster Name>...</Exact Roster Name> "
    "and close the tag. Write prose, with the spoken words inside those tags.]"
)
_NARRATION_COPIED_EXAMPLE_REPAIR_SUFFIX = (
    "\n\n[REPAIR: Do not reuse card sample lines. Write a fresh spoken reply for this beat.]"
)
_NARRATION_INSTRUCTION_LEAK_REPAIR_SUFFIX = (
    "\n\n[REPAIR: Write the scene itself. Do not plan, quote instructions, "
    "or use placeholder tags.]"
)


def _wrote_nothing(response: object) -> bool:
    """The model answered without a word. Most often it thought until its room was used up."""
    text = str(response or "").strip()
    return not text or EMPTY_REPLY in text or EMPTY_STREAM in text


_CUT_END_RE = re.compile(r"[.!?\u2026\"'\u201d\u2019)\]*>\u2014\u3002\uff01\uff1f\u300d\u300f-]\s*$")
_FULL_SENTENCE_RE = re.compile(r"(?s)^.*(?:[.!?\u2026][\"'\u201d\u2019)*]*(?=\s|<|$)|[\u3002\uff01\uff1f]|</[^<>]*>)")


def _cut_mid_sentence(raw: object) -> bool:
    """The reply stopped inside a sentence and never reached its closing ledger."""
    text = str(raw or "").strip()
    return bool(text) and "<ledger" not in text and not text.startswith("{") and not _CUT_END_RE.search(text)


def _last_full_sentence(raw: object) -> str:
    """The reply without its broken end. The speaker tag it was cut in is closed again."""
    match = _FULL_SENTENCE_RE.match(str(raw or ""))
    text = match.group(0).rstrip() if match else ""
    opened = re.findall(r"<(/?)([^<>/]*)>", text)
    if opened and not opened[-1][0]:
        text = text[: text.rfind("<")].rstrip() if text.endswith(">") else f"{text}</{opened[-1][1]}>"
    return text


def _answered_locally() -> bool:
    from engine.llm_router import get_last_llm_route
    from engine.llm_router.cooldowns import is_local_provider

    return is_local_provider((get_last_llm_route() or {}).get("provider"))


class NarrationStages:
    """Narrator stream helpers and `_stage_llm_narration`."""

    async def _emit_stream_event(self, event_type: str, **payload) -> None:
        if self.stream_events is None:
            return
        await self.stream_events.put({"type": event_type, **payload})

    async def _narrator_llm_call(self, prompt: str, system: str, nar_kw: dict) -> tuple[str, str]:
        """Call narrator task; stream narration/dialogue events or token deltas when streaming."""
        tc = self.tc
        tc.context["_narration_fallback_used"] = False
        if self.stream_events is not None:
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
                if isinstance(piece, StreamRestart):
                    chunks.clear()
                    await self._emit_stream_event("stream_clear")
                    continue
                text = str(piece or "")
                if not text:
                    continue
                if text.startswith("[All providers failed") or text.startswith("API Error:") or text.startswith("[Stream Error:"):
                    stream_broken = True
                    if not chunks and _wrote_nothing(text):
                        nar_kw = {**nar_kw, "enable_thinking": False}
                    break
                chunks.append(text)
                await self._emit_stream_event("chunk", text=text)
            if not stream_broken and chunks:
                full = "".join(chunks)
                from engine.llm_router import (
                    estimate_prompt_tokens,
                    estimate_token_count,
                    get_last_llm_route,
                    get_last_stream_cache,
                    get_last_stream_usage,
                )

                stream_p, stream_c = get_last_stream_usage()
                few_shot = nar_kw.get("few_shot")
                p_tok = stream_p or estimate_prompt_tokens(prompt, system, few_shot)
                c_tok = stream_c or max(1, estimate_token_count(full))
                tc.turn_p_tokens += p_tok
                tc.turn_c_tokens += c_tok
                stream_cache = get_last_stream_cache()
                stream_status = json.dumps(stream_cache) if stream_cache else ""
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
                    # A skipped provider still produced this beat. Only an error
                    # take stays out of episodic search.
                    tc.context["_narration_fallback_used"] = _is_provider_error_text(full)
                except Exception:
                    pass
                return full, stream_status

        tc.response, p, c, tc.status = await llm_ask(
            "narrator",
            prompt,
            system=system,
            routing_config=tc.routing_config,
            **nar_kw,
        )
        tc.turn_p_tokens += p
        tc.turn_c_tokens += c
        try:
            from engine.llm_router import get_last_reasoning

            reasoning = get_last_reasoning().strip()
            if reasoning:
                tc.diagnostics["narrator_reasoning"] = reasoning
        except Exception:
            pass
        self._note_narration_fallback()
        if not _is_provider_error_text(tc.response):
            tc.response = self._with_angle_tags(str(tc.response or ""))
            self._adopt_tagged_prose(tc.response)
        return tc.response, tc.status

    def _note_narration_fallback(self) -> None:
        """Mark only an unusable narrator reply.

        ``fallback_used`` means an earlier provider was skipped or failed. The
        reply that actually landed is still the kept beat and has to stay
        searchable after it leaves ``<history>``.
        """
        tc = self.tc
        tc.context["_narration_fallback_used"] = _is_provider_error_text(str(tc.response or ""))

    def _harvest_social_take(self, raw: str) -> str:
        from engine.director.take import pop_social_take

        take, cleaned = pop_social_take(raw)
        self.tc.context["_social_take_raw"] = take
        return cleaned

    def _adopt_tagged_prose(self, raw: str) -> None:
        from engine.context import user_character_label_for_prompt
        from engine.narration_panels.player_speech import enforce_player_speech
        from engine.narration_panels.speaker_lines import (
            speaker_lines_to_tagged_prose,
            text_has_speaker_lines,
        )
        from engine.narration_panels.tagged_prose import (
            drop_unknown_speaker_spans,
            format_segments_as_tagged_text,
            tagged_prose_to_segments,
        )
        from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw

        tc = self.tc
        text = self._harvest_social_take(str(raw or "").strip())
        from engine.narration_panels.ledger_tail import peel_ledger_tail
        from engine.narration_panels.tagged_prose import drop_later_conflicting_scene_tag

        text, later_scene = drop_later_conflicting_scene_tag(
            text, context=tc.context
        )
        if later_scene:
            tc.diagnostics["later_scene_tag_dropped"] = list(later_scene)
        # Scene commit reads this, not the raw reply. A later conflicting
        # place tag is already gone, and so is a place tag inside a social take.
        tc.context["_narrator_scene_source"] = text
        from engine.presence import who_may_speak

        active_roster = who_may_speak(tc.context, text)
        text, ledger = peel_ledger_tail(text, roster=active_roster)
        tc.context["_narrator_ledger"] = ledger
        if not text:
            return
        # Older beats used [[Name]] lines; rewrite them to the live wire shape first.
        if text_has_speaker_lines(text):
            text = speaker_lines_to_tagged_prose(text, active_roster)
        text, repair_diag = repair_tagged_narrator_raw(
            text,
            active_roster,
            source_text=str(tc.user_input or ""),
        )
        if not text:
            return
        text, unknown_warnings = drop_unknown_speaker_spans(text, active_roster)
        if not str(text or "").strip():
            tc.narration_document = None
            tc.narration_segments = []
            tc.diagnostics["tagged_narration_canonical"] = ""
            tc.diagnostics["narration_structured"] = {
                "mode": "tagged_prose",
                "dialogue_count": 0,
                "parse": {"warnings": list(unknown_warnings or [])},
            }
            return
        segments, parse_diag = tagged_prose_to_segments(text, active_roster=active_roster)
        if unknown_warnings:
            parse_diag.setdefault("warnings", [])
            for warning in unknown_warnings:
                if warning not in parse_diag["warnings"]:
                    parse_diag["warnings"].append(warning)
        if repair_diag:
            parse_diag = {**parse_diag, "repair": repair_diag}
        if not segments:
            return
        # Reuse dialogue-row guard via a synthetic document, then re-splice.
        dialogue_rows = []
        narr_parts: list[str] = []
        d_idx = 0
        for seg in segments:
            if seg.get("type") == "dialogue":
                d_idx += 1
                did = f"D{d_idx}"
                spk = str(seg.get("speaker") or "Narrator")
                narr_parts.append(f"[[{did}:{spk}]]")
                dialogue_rows.append(
                    {"id": did, "speaker": spk, "text": str(seg.get("text") or "")}
                )
            else:
                narr_parts.append(str(seg.get("text") or ""))
        doc = {"narration": " ".join(n for n in narr_parts if n).strip(), "dialogue": dialogue_rows}
        player = user_character_label_for_prompt(tc.context)
        doc, dropped = enforce_player_speech(
            doc,
            user_input=tc.user_input,
            roster=active_roster,
            player_name=player,
        )
        doc = strip_defeated_from_narration_document(doc, tc.context)
        from engine.narration_panels.splice import splice_narration_and_dialogue

        tc.narration_document = None
        tc.narration_segments = splice_narration_and_dialogue(
            doc.get("narration") or "",
            doc.get("dialogue") or [],
        )
        tc.diagnostics["tagged_narration_canonical"] = format_segments_as_tagged_text(
            tc.narration_segments
        )
        diag = {
            "mode": "tagged_prose",
            "dialogue_count": len(doc.get("dialogue") or []),
            "parse": parse_diag,
        }
        if dropped:
            diag["dropped_dialogue"] = dropped
        tc.diagnostics["narration_structured"] = diag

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
                narration_contains_legacy_dialogue_lines,
                normalize_structured_narration_document,
            )
            from engine.narration_panels.schemas import MARKER_RE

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

    def _drop_speakers_absent_after_commit(self) -> None:
        """Speech was checked before the company commit. Check it again after.

        A tag for someone the commit removed does not stay in this beat.
        An untagged sentence that stages someone who is not on the roster
        does not either. Speech about them stays.
        """
        from engine.narration_panels.tagged_prose import narration_for_final_roster

        tc = self.tc
        roster = tc.context.get("characters") or []
        source = str(tc.final_output or "").strip()
        if not source:
            source = str(tc.diagnostics.get("tagged_narration_canonical") or "").strip()
        if not source:
            return
        text, segments, warnings = narration_for_final_roster(
            source, roster, context=tc.context
        )
        if not warnings:
            return
        tc.narration_segments = segments
        tc.final_output = text
        tc.diagnostics["tagged_narration_canonical"] = text
        structured = tc.diagnostics.setdefault("narration_structured", {})
        if isinstance(structured, dict):
            structured["post_commit_dropped_speakers"] = list(warnings)
        doc = tc.narration_document
        if isinstance(doc, dict) and doc.get("dialogue"):
            from engine.narration_panels.schemas import resolve_roster_speaker

            doc["dialogue"] = [
                row
                for row in doc.get("dialogue") or []
                if isinstance(row, dict)
                and resolve_roster_speaker(
                    str(row.get("speaker") or ""), roster, fuzzy=True
                )
            ]

    def _apply_narration_safety_filters(self):
        from engine.pipeline.narration import _strip_auxiliary_narrator_tags

        tc = self.tc
        tc.final_output = suppress_defeated_dialogue(tc.final_output, tc.context)
        tc.final_output = _strip_auxiliary_narrator_tags(tc.final_output or "")

    def _clamp_narration_output_length(self) -> None:
        """Cut a reply that ran away (no quality retry loop)."""
        from engine.narration_pacing import narration_runaway_chars, truncate_prose_to_max_chars
        from engine.pipeline.narration import _strip_auxiliary_narrator_tags

        tc = self.tc
        max_len = narration_runaway_chars(tc.context)
        prose = _strip_auxiliary_narrator_tags(str(tc.final_output or ""))
        if len(prose) > max_len:
            tc.diagnostics["narration_clamped"] = {
                "from_chars": len(prose),
                "max_chars": max_len,
            }
            prose = truncate_prose_to_max_chars(prose, max_len)
        tc.final_output = prose
        structured = tc.diagnostics.get("narration_structured")
        if (
            isinstance(structured, dict)
            and str(structured.get("mode") or "") == "tagged_prose"
            and not tc.narration_document
            and tc.diagnostics.get("narration_clamped")
        ):
            from engine.narration_panels.tagged_prose import (
                format_segments_as_tagged_text,
                tagged_prose_to_segments,
            )

            from engine.presence import who_may_speak

            roster = who_may_speak(tc.context, self._scene_raw_for_commit())
            segments, _parse = tagged_prose_to_segments(prose, active_roster=roster)
            if segments:
                tc.narration_segments = segments
                canon = format_segments_as_tagged_text(segments) or prose
                if len(canon) > max_len:
                    canon = truncate_prose_to_max_chars(canon, max_len)
                    segments, _parse = tagged_prose_to_segments(canon, active_roster=roster)
                    if segments:
                        tc.narration_segments = segments
                        canon = format_segments_as_tagged_text(segments) or canon
                tc.final_output = canon
                tc.diagnostics["tagged_narration_canonical"] = canon
                structured["dialogue_count"] = sum(
                    1 for row in tc.narration_segments if str(row.get("type") or "") == "dialogue"
                )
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

    def _scene_raw_for_commit(self) -> str:
        """Place tags from the beat the player will keep, not the raw reply."""
        tc = self.tc
        scene_raw = tc.context.get("_narrator_scene_source") if isinstance(tc.context, dict) else None
        if not isinstance(scene_raw, str):
            return str(tc.response or "")
        return scene_raw

    def _clear_narration_attempt_state(self) -> None:
        tc = self.tc
        tc.narration_document = None
        tc.narration_segments = None
        tc.diagnostics.pop("narration_structured", None)
        if isinstance(tc.context, dict):
            tc.context.pop("_narrator_scene_source", None)

    def _with_angle_tags(self, raw: str) -> str:
        """The reply with ``[Name]`` and ``[Present]`` read as tags, before anything looks for tags."""
        from engine.narration_panels.square_tags import (
            angle_block_tags,
            angle_speaker_tags,
            drop_place_heading,
        )
        from engine.presence import who_may_speak

        context = self.tc.context if isinstance(self.tc.context, dict) else {}
        text = angle_block_tags(raw)
        if "[" in text:
            # Whom the reply brings in is read from its own tags, so those come first.
            text = angle_speaker_tags(text, who_may_speak(context, text))
        text = drop_place_heading(text, context)
        if text != raw:
            self.tc.diagnostics["square_tags_read"] = True
        return text

    def _apply_narration_extract_from_response(self) -> dict:
        """Set ``tc.final_output`` from response / structured document; return parse diag."""
        tc = self.tc
        raw = str(tc.response or "")
        if _is_provider_error_text(raw):
            tc.final_output, narration_parse = _extract_narration_from_response(raw)
            if narration_parse:
                tc.diagnostics["narration_parse"] = narration_parse
            return narration_parse if isinstance(narration_parse, dict) else {}
        raw = tc.response = self._with_angle_tags(raw)
        if not tc.narration_segments:
            self._adopt_tagged_prose(raw)
        harvested = self._harvest_social_take(raw)
        tc.final_output, narration_parse = _extract_narration_from_response(harvested)
        structured = tc.diagnostics.get("narration_structured") or {}
        if structured.get("mode") == "tagged_prose" and not tc.narration_document:
            canon = str(tc.diagnostics.get("tagged_narration_canonical") or "").strip()
            if not canon:
                from engine.narration_panels.tagged_prose import format_segments_as_tagged_text

                canon = format_segments_as_tagged_text(tc.narration_segments)
            tc.final_output = canon
            narration_parse = dict(tc.diagnostics.get("narration_structured") or {})
            narration_parse.setdefault("mode", "tagged_prose")
        elif tc.narration_document:
            from engine.narration_panels.splice import format_narration_document_as_legacy_text

            tc.final_output = format_narration_document_as_legacy_text(tc.narration_document)
            narration_parse = {
                "mode": "structured_spliced",
                "dialogue_count": len(tc.narration_document.get("dialogue") or []),
            }
        if narration_parse:
            tc.diagnostics["narration_parse"] = narration_parse
        try:
            from engine.context.prompts.blocks import _narrator_social_scene
            from engine.narration_panels.format_metrics import shadow_format_compare

            raw_narr = str(tc.response or "")
            roster = tc.context.get("characters") or []
            tc.diagnostics["narration_format_shadow"] = shadow_format_compare(
                raw_narr,
                roster,
                live_arm="tagged",
                expect_dialogue=_narrator_social_scene(tc.context)
                and bool(str(tc.user_input or "").strip()),
            )
        except Exception:
            pass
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
            "tagged_prose",
        ):
            return bool(tc.narration_segments)
        return False

    def _adopt_prose_display_fallback(self) -> bool:
        """Show the stripped beat as narration when speaker rows cannot be kept."""
        from engine.narration_panels.tagged_prose_repair import (
            flatten_tagged_prose_for_display,
        )

        tc = self.tc
        # Scene commit already kept this beat. The raw reply still has a
        # conflicting tail that the player must not see.
        source = ""
        if isinstance(tc.context, dict):
            held = tc.context.get("_narrator_scene_source")
            if isinstance(held, str) and held.strip():
                source = held
        if not source:
            source = str(tc.response or "")
        plain = flatten_tagged_prose_for_display(
            source,
            tc.context.get("characters") or [],
        )
        if len(plain) < 20:
            return False
        # Structured adoption already peeled a ledger. When the player is about to see
        # other words than it was written for, its rows must not commit; the analyst
        # reads the shown text instead. A reply whose only fault is that nobody spoke
        # is shown word for word, and keeps its facts.
        from engine.narration_panels.quality import _user_expects_spoken_reply

        parsed = [s for s in tc.narration_segments or [] if isinstance(s, dict)]
        only_lacks_speech = (
            _user_expects_spoken_reply(str(tc.user_input or ""))
            and all(s.get("type") == "narration" for s in parsed)
            and " ".join(str(s.get("text") or "") for s in parsed).split() == plain.split()
        )
        if isinstance(tc.context, dict) and not only_lacks_speech:
            tc.context["_narrator_ledger"] = {
                "closed": False,
                "force_callback": True,
                "explicit_none": False,
                "rows": [],
                "rejected_form": 0,
            }
            tc.diagnostics["ledger_display_rollback"] = "prose_fallback"
        tc.narration_document = None
        tc.narration_segments = [{"type": "narration", "text": plain}]
        tc.final_output = plain
        tc.diagnostics["narration_structured"] = {
            "mode": "prose_fallback",
            "dialogue_count": 0,
        }
        tc.diagnostics["narration_parse"] = {"mode": "prose_fallback"}
        tc.diagnostics["tagged_narration_canonical"] = plain
        return True

    async def _narrator_with_quality_gate(
        self,
        prompt: str,
        system: str,
        nar_kw: dict,
        nar_max_i: int,
    ) -> tuple[bool, str]:
        """Call narrator with trunc + quality retries; return (accepted, fail_reason)."""
        from engine.model_context import reply_room_tokens
        from engine.narration_quality import narration_turn_acceptance

        tc = self.tc
        nar_kw_attempt = dict(nar_kw)
        quality_retries: list[dict] = []
        fail_reason = "inadequate_narration"
        prev_fail_reason = ""
        prompt_attempt = prompt
        cut_take = ""

        for quality_attempt in range(_NARRATION_QUALITY_MAX_ATTEMPTS):
            if quality_attempt > 0:
                await self._emit_stream_event("stream_clear")
                await self._emit_stream_event(
                    "stream_phase",
                    phase="retry",
                    message="Rewriting narration…",
                )
                if _wrote_nothing(tc.response) or prev_fail_reason == "cut_mid_sentence":
                    nar_kw_attempt["enable_thinking"] = False
                self._clear_narration_attempt_state()
                prompt_attempt = prompt
                if prev_fail_reason == "tagged_format_unparsed":
                    prompt_attempt = f"{prompt}{_NARRATION_TAGGED_FORMAT_REPAIR_SUFFIX}"
                elif prev_fail_reason == "copied_example_dialogue":
                    prompt_attempt = f"{prompt}{_NARRATION_COPIED_EXAMPLE_REPAIR_SUFFIX}"
                elif prev_fail_reason == "instruction_leak":
                    prompt_attempt = f"{prompt}{_NARRATION_INSTRUCTION_LEAK_REPAIR_SUFFIX}"
                old_max = int(nar_kw_attempt.get("max_tokens") or nar_max_i)
                # A longer reply must not push the story out of a small window.
                new_max = min(
                    _NARRATION_MAX_TOKENS_CAP,
                    old_max + _NARRATION_TOKEN_BUMP,
                    reply_room_tokens("narrator", prompt_attempt, system),
                )
                if new_max > old_max:
                    nar_kw_attempt["max_tokens"] = new_max
                    nar_max_i = new_max

            for trunc_attempt in range(2):
                tc.response, tc.status = await self._narrator_llm_call(
                    prompt_attempt,
                    system,
                    nar_kw_attempt,
                )
                if tc.diagnostics.get("stream_interrupted") and not tc.diagnostics.get(
                    "stream_partial_kept"
                ):
                    partial = str(tc.response or "")
                    from engine.narration_panels.quality import narration_turn_acceptance

                    kept, _keep_reason = narration_turn_acceptance(
                        tc.context,
                        final_output=partial,
                        raw_response=partial,
                    )
                    if kept:
                        tc.diagnostics["stream_partial_kept"] = dict(
                            tc.diagnostics.get("stream_interrupted") or {}
                        )
                    else:
                        tc.diagnostics["narration_quality_retries"] = quality_retries
                        return False, "stream_interrupted"
                break

            narration_parse = self._apply_narration_extract_from_response()
            self._clamp_narration_output_length()
            structured_diag = tc.diagnostics.get("narration_structured")
            structured_diag = structured_diag if isinstance(structured_diag, dict) else None
            ok, reason = narration_turn_acceptance(
                tc.context,
                final_output=tc.final_output,
                raw_response=str(tc.response or ""),
                parse_diag=narration_parse,
                structured_diag=structured_diag,
                narration_segments=tc.narration_segments,
                user_input=tc.user_input,
            )
            if ok and _cut_mid_sentence(tc.response):
                # Thinking or a small limit used up the room. One more try, except on a slow local model.
                if cut_take or _answered_locally():
                    self._keep_full_sentences(tc.response)
                else:
                    cut_take, ok, reason = str(tc.response), False, "cut_mid_sentence"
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
            # Speaker rows are already the repaired shape. A tag that still
            # cannot be shown becomes the narration block, and the turn is kept.
            if fail_reason == "tagged_format_unparsed" and self._adopt_prose_display_fallback():
                tc.diagnostics["narration_quality_retries"] = quality_retries
                tc.diagnostics["narration_display_fallback"] = "prose"
                return True, ""
            if (
                fail_reason == "copied_example_dialogue"
                and quality_attempt + 1 >= _NARRATION_QUALITY_MAX_ATTEMPTS
            ):
                tc.diagnostics["narration_quality_retries"] = quality_retries
                tc.diagnostics["copied_example_dialogue_kept"] = True
                return True, ""

        tc.diagnostics["narration_quality_retries"] = quality_retries
        if cut_take and self._keep_full_sentences(cut_take):
            return True, ""
        return False, fail_reason

    def _keep_full_sentences(self, raw: str) -> bool:
        """Show a reply that was cut off up to its last full sentence."""
        tc = self.tc
        text = _last_full_sentence(raw)
        if not text:
            return False
        self._clear_narration_attempt_state()
        tc.response = text
        self._adopt_tagged_prose(text)
        self._apply_narration_extract_from_response()
        self._clamp_narration_output_length()
        tc.diagnostics["narration_cut_mid_sentence"] = True
        return True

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
        _primary_prov = ""
        _primary_model = ""
        if _nar_chain is not None:
            try:
                _primary = _nar_chain.primary()
                _primary_prov = str(_primary.provider or "")
                _primary_model = str(_primary.model or "")
            except (AttributeError, TypeError):
                pass
        tc.context["_narration_output_mode"] = "tagged_prose"
        tc.diagnostics["narration_output_mode"] = "tagged_prose"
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
            if tc.sampling.get("top_k") is not None:
                try:
                    ask_kw["top_k"] = int(tc.sampling["top_k"])
                except (TypeError, ValueError):
                    pass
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
            # Narrator uses its routing assignment. inference.model is one shared
            # field and must not replace the narrator model (or intent's).
            if api_key_ov:
                kw["api_key"] = api_key_ov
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
            tc.diagnostics["narration_repetition_reprime"] = bool(
                tc.context.get("_force_narration_few_shot")
            )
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

            from engine.narration_pacing import (
                clamp_narration_temperature,
                clamp_regen_narration_temperature,
            )

            _nar_raw = (
                tc.sampling.get("narration_temperature")
                if tc.sampling and tc.sampling.get("narration_temperature") is not None
                else inf.get("narration_temperature", 0.75)
            )
            _regen_draw = bool(tc.sampling and tc.sampling.get("regenerate"))
            nar_temp = (
                clamp_regen_narration_temperature(_nar_raw)
                if _regen_draw
                else clamp_narration_temperature(_nar_raw)
            )
            nar_kw = _nar_router_kw(nar_temp)
            scenario_prev = " ".join(
                str(tc.context.get("starting_scenario") or "").split()
            ).strip()
            if len(scenario_prev) > 160:
                scenario_prev = scenario_prev[:159] + "…"
            tc.diagnostics["starting_scenario_preview"] = scenario_prev
            tc.diagnostics["narration_few_shot"] = {
                "used": False,
                "reprime": bool(tc.diagnostics.get("narration_repetition_reprime")),
                "source": "none",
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

        tc.diagnostics["narrator_system"] = str(tc.context.get("system") or "")
        tc.diagnostics["narration_prompt"] = tc.narration_prompt
        tc.diagnostics["raw_response"] = tc.response
        tc.diagnostics["retrieval"] = tc.context.get("_last_retrieval_debug", {})
        tc.diagnostics["nce"] = tc.context.get("_last_nce_debug", {})
        tc.diagnostics["referenced_entities"] = tc.context.get("_last_referenced_entities_debug", {})
        np = tc.narration_prompt
        tc.diagnostics["prompt_blocks"] = {
            "context_manifest": _extract_tag_block(np, "context_manifest"),
            "world_context": _extract_tag_block(np, "world_context"),
            "logic_constraints": _extract_tag_block(np, "logic_constraints"),
            "now": _extract_tag_block(np, "now"),
            "session_snapshot": _extract_tag_block(np, "now"),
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

        scene_raw = self._scene_raw_for_commit()
        resolve_and_apply_narrator_scene(
            tc.context,
            narration_document=tc.narration_document,
            raw_response=scene_raw,
            turn_events=tc.turn_events,
            diagnostics=tc.diagnostics,
            spoke=[
                str(row.get("speaker") or "")
                for row in tc.narration_segments or []
                if isinstance(row, dict) and row.get("type") == "dialogue"
            ],
        )
        self._drop_speakers_absent_after_commit()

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
        if not str(tc.final_output or "").strip():
            self._narration_stage_fail("empty_narration")
            return

        # Hand panels to the client as soon as narration is accepted — do not
        # wait for post_sync bookkeeping (prose lint / social take / sync math).
        # post_sync may re-emit content_ready if lint rewrites the text.
        if self.stream_events is not None and str(tc.final_output or "").strip():
            from engine.pipeline.turn_post_sync import build_turn_panels_from_narration

            early_panels = build_turn_panels_from_narration(tc)
            if early_panels:
                tc.panels = list(early_panels)
                await self._emit_stream_event(
                    "content_ready",
                    narration_text=str(tc.final_output or ""),
                    panels=list(tc.panels),
                )

