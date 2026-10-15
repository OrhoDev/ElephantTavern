"""Turn-level narrator output acceptance (min length, salvage, truncated JSON)."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

_SENTENCE_END_RE = re.compile(r"[.!?\"'\u201d\u00bb]\s*$")
# OpenRouter free / safety models sometimes emit classifier labels instead of prose.
_SAFETY_META_RE = re.compile(
    r"(?is)\buser\s*safety\s*:\s*\w+|\bresponse\s*safety\s*:\s*\w+",
)


def narration_turn_acceptance(
    context: Optional[dict],
    *,
    final_output: str = "",
    raw_response: str = "",
    parse_diag: Optional[Dict[str, Any]] = None,
    structured_diag: Optional[Dict[str, Any]] = None,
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
