"""Turn-level narrator output acceptance (min length, salvage, truncated JSON)."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

_SENTENCE_END_RE = re.compile(r"[.!?\"'\u201d\u00bb]\s*$")
# OpenRouter free / safety models sometimes emit classifier labels instead of prose.
_SAFETY_META_RE = re.compile(
    r"(?is)\buser\s*safety\s*:\s*\w+|\bresponse\s*safety\s*:\s*\w+",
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

    if raw:
        from engine.narration_panels.repair import narrator_json_looks_truncated

        if narrator_json_looks_truncated(raw):
            return False, "truncated_json"

    min_len = narration_min_chars(context)
    plen = len(prose)
    if plen < min_len:
        return False, "below_min_chars"

    mode = str(structured.get("mode") or "").strip()
    if mode == "repair_fallback" and plen < min_len:
        return False, "salvage_inadequate"

    if plen < max(20, int(min_len * 0.4)) and not _SENTENCE_END_RE.search(prose):
        return False, "prose_incomplete"

    segs = list(narration_segments or [])
    if segs:
        from engine.context.prompts.blocks import _narrator_social_scene
        from engine.narration_panels.tagged_prose_repair import (
            segments_have_dialogue_format_issues,
            segments_have_leaked_roster_tags,
        )

        roster = (context or {}).get("characters") or []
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
