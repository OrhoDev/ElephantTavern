"""Turn-level narrator output acceptance (min length, salvage, truncated JSON)."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from engine.name_ids import shown_length

_SENTENCE_END_RE = re.compile(r"[.!?\"'\u201d\u00bb]\s*$")
# OpenRouter free / safety models sometimes emit classifier labels instead of prose.
_SAFETY_META_RE = re.compile(
    r"(?is)\buser\s*safety\s*:\s*\w+|\bresponse\s*safety\s*:\s*\w+",
)
# Prompt placeholders and instruction echoes are not a scene beat.
_PLACEHOLDER_TAG_RE = re.compile(
    r"(?is)<\s*(?:present|scene_update)\b[^>]*>\s*"
    r"(?:exact\s+)?(?:roster\s+name|site\s+name)\s*"
    r"(?:</\s*(?:present|scene_update)\s*>|&?</\s*>)",
)
_INSTRUCTION_LEAK_MARKERS = (
    "did not speak aloud this turn",
    "keep their voice silent",
    "line carries no quotation marks",
    "next scene beat",
    "output contract",
    "output_contract",
)
# The model talking to itself: our tag name as a plain word, or a heading for its draft.
_SCENE_TAG_RE = re.compile(r"(?i)</?\s*scene_update\b[^>]*>")
_DRAFT_HEADING_RE = re.compile(r"(?im)^\s*(?:final version|prose|draft|revised(?: version)?|narration)\s*:\s*$")
_PLANNING_OPEN_RE = re.compile(
    r"(?is)^\s*(?:we need to|i need to|let me|okay,? so)\b"
)


def _user_expects_spoken_reply(user_input: str) -> bool:
    text = str(user_input or "").strip().lower()
    if not text:
        return False
    if "?" in text:
        return True
    return text.startswith(
        ("what ", "why ", "how ", "when ", "where ", "who ", "can you", "will you", "could you")
    )


def narration_turn_acceptance(
    context: Optional[dict],
    *,
    final_output: str = "",
    raw_response: str = "",
    parse_diag: Optional[Dict[str, Any]] = None,
    structured_diag: Optional[Dict[str, Any]] = None,
    narration_segments: Optional[list] = None,
    user_input: str = "",
) -> Tuple[bool, str]:
    """Return (accepted, reason). Empty reason when accepted."""
    from engine.narration_pacing import narration_min_chars

    parse = parse_diag if isinstance(parse_diag, dict) else {}
    structured = structured_diag if isinstance(structured_diag, dict) else {}
    err = str(parse.get("error") or "").strip()
    if err in ("empty_narration", "provider_error"):
        return False, err

    prose = str(final_output or "").strip()
    if not prose or prose == "(No narration block returned.)":
        return False, "empty_narration"

    raw = str(raw_response or "").strip()
    from engine.pipeline.narration import _is_provider_error_text

    if _is_provider_error_text(prose) or _is_provider_error_text(raw):
        return False, "provider_error"
    if _SAFETY_META_RE.search(prose) or (raw and _SAFETY_META_RE.search(raw)):
        return False, "safety_meta_leak"
    if _narration_leaks_instructions(prose, raw):
        return False, "instruction_leak"

    if raw:
        from engine.narration_panels.repair import narrator_json_looks_truncated

        if narrator_json_looks_truncated(raw):
            return False, "truncated_json"

    segs = list(narration_segments or [])
    roster = (context or {}).get("characters") or []
    if roster:
        from engine.narration_panels.tagged_prose_repair import (
            narration_text_has_leaked_roster_tag,
        )

        if narration_text_has_leaked_roster_tag(prose, roster):
            return False, "tagged_format_unparsed"
    if _dialogue_copies_card_examples(context, segs, prose):
        return False, "copied_example_dialogue"

    min_len = narration_min_chars(context)
    plen = shown_length(prose)
    if plen < min_len:
        return False, "below_min_chars"

    mode = str(structured.get("mode") or "").strip()
    if mode == "repair_fallback" and plen < min_len:
        return False, "salvage_inadequate"

    if plen < max(20, int(min_len * 0.4)) and not _SENTENCE_END_RE.search(prose):
        return False, "prose_incomplete"

    if segs:
        from engine.context.prompts.blocks import _narrator_social_scene
        from engine.narration_panels.tagged_prose_repair import (
            segments_have_dialogue_format_issues,
            segments_have_leaked_roster_tags,
        )

        if segments_have_leaked_roster_tags(segs, roster):
            return False, "tagged_format_unparsed"
        if segments_have_dialogue_format_issues(segs, roster):
            return False, "tagged_format_unparsed"
        if _narrator_social_scene(context):
            npc_names = [
                str(r.get("name") or "").strip()
                for r in roster
                if isinstance(r, dict) and not r.get("is_player") and str(r.get("name") or "").strip()
            ]
            dialogue_count = sum(1 for s in segs if str(s.get("type") or "") == "dialogue")
            if (
                npc_names
                and dialogue_count == 0
                and _user_expects_spoken_reply(
                    user_input or str((context or {}).get("user_input") or "")
                )
            ):
                return False, "tagged_format_unparsed"

    return True, ""


def _narration_leaks_instructions(prose: str, raw: str) -> bool:
    """True when the reply is planning notes or a copy of the prompt contract."""
    blob = f"{prose}\n{raw}".strip()
    if not blob:
        return False
    if _PLACEHOLDER_TAG_RE.search(blob):
        return True
    low = blob.lower()
    if any(marker in low for marker in _INSTRUCTION_LEAK_MARKERS):
        return True
    if "scene_update" in _SCENE_TAG_RE.sub("", low) or _DRAFT_HEADING_RE.search(blob):
        return True
    head = (prose or raw).strip()
    if _PLANNING_OPEN_RE.search(head) and (
        "user action" in low or "scene beat" in low or "output contract" in low
    ):
        return True
    return False


def _dialogue_copies_card_examples(
    context: Optional[dict],
    segs: list,
    prose: str,
) -> bool:
    """True when a spoken line is a verbatim card sample, not a live reply."""
    from engine.authoring import normalize_spoken_example, spoken_example_bodies

    ctx = context if isinstance(context, dict) else {}
    user = str(ctx.get("user_character") or "")
    samples = set()
    for row in ctx.get("characters") or []:
        if not isinstance(row, dict) or row.get("is_player"):
            continue
        samples.update(spoken_example_bodies(row, user=user))
    if not samples:
        return False
    spoken_lines: list[str] = []
    for seg in segs or []:
        if str(seg.get("type") or "") != "dialogue":
            continue
        spoken_lines.append(normalize_spoken_example(str(seg.get("text") or "")))
    if not spoken_lines:
        spoken_lines = [
            normalize_spoken_example(part)
            for part in str(prose or "").replace("\n", ".").split(".")
        ]
    return any(line in samples for line in spoken_lines if line)


def narration_ok_for_analyst(
    context: Optional[dict],
    *,
    final_output: str = "",
    raw_response: str = "",
    parse_diag: Optional[Dict[str, Any]] = None,
    structured_diag: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """Same gate as turn commit; used by DPR material corroboration and post-sync."""
    return narration_turn_acceptance(
        context,
        final_output=final_output,
        raw_response=raw_response,
        parse_diag=parse_diag,
        structured_diag=structured_diag,
    )
