import re

_NARRATION_BLOCK_RE = re.compile(
    r"<\s*narration\b[^>]*>(.*?)</\s*narration\s*>",
    re.DOTALL | re.IGNORECASE,
)
_NARRATION_OPEN_RE = re.compile(
    r"<\s*narration\b[^>]*>(.*)",
    re.DOTALL | re.IGNORECASE,
)
_STREAM_ERROR_RE = re.compile(r"\[Stream Error:[^\]]*\]", re.IGNORECASE)
_AUX_NARRATOR_TAG_NAMES = (
    "scene_update",
    "present",
    "world_update",
    "analysis",
    "resolved_npc_actions",
    "user_action",
    "turn_frame",
    "social_take",
    "social_stage",
    "ledger",
    "output",
    "output_contract",
)


def _strip_auxiliary_narrator_tags(text: str) -> str:
    """Remove legacy side-channel tags so plain-prose extraction stays clean."""
    out = str(text or "")
    for tag in _AUX_NARRATOR_TAG_NAMES:
        out = re.sub(
            rf"<\s*{tag}\b[^>]*>.*?</\s*{tag}\s*>",
            "",
            out,
            flags=re.DOTALL | re.IGNORECASE,
        )
    out = re.sub(
        r"<\s*ledger\b[^>]*>.*",
        "",
        out,
        flags=re.DOTALL | re.IGNORECASE,
    )
    # A model sometimes closes a prompt wrapper it never opened.
    orphan_closes = "|".join(re.escape(tag) for tag in _AUX_NARRATOR_TAG_NAMES)
    out = re.sub(
        rf"</\s*(?:{orphan_closes})\s*>",
        "",
        out,
        flags=re.IGNORECASE,
    )
    return out.strip()


def wrap_narration_prose(prose: str) -> str:
    """Wrap narrator prose in <narration> tags (pipeline-owned; model writes prose only)."""
    body = str(prose or "").strip()
    if not body:
        return "<narration>\n</narration>"
    return f"<narration>\n{body}\n</narration>"


def _is_provider_error_text(text: str) -> bool:
    cleaned = str(text or "").strip()
    return bool(
        re.search(r"rate\s*limit", cleaned, re.I)
        or cleaned.startswith("ERROR:")
        or cleaned.startswith("API Error")
        or cleaned.startswith("[All providers failed")
        or cleaned.startswith("[Stream Error:")
        or cleaned.startswith("[Routing error:")
    )


def _extract_narration_from_response(response: str) -> tuple[str, dict]:
    """Parse narrator LLM output; accept tagged or plain prose."""
    cleaned = _STREAM_ERROR_RE.sub("", str(response or "")).strip()
    parse_diag: dict = {}
    narration_match = _NARRATION_BLOCK_RE.search(cleaned)
    if narration_match:
        return _strip_auxiliary_narrator_tags(narration_match.group(1)), parse_diag
    narration_open = _NARRATION_OPEN_RE.search(cleaned)
    if narration_open:
        parse_diag = {"partial": True, "reason": "missing_closing_narration_tag"}
        return _strip_auxiliary_narrator_tags(narration_open.group(1)), parse_diag
    if _is_provider_error_text(cleaned):
        parse_diag = {"error": "provider_error", "raw": cleaned[:500]}
        return cleaned, parse_diag
    prose = _strip_auxiliary_narrator_tags(cleaned)
    if prose:
        from engine.narration_panels.repair import (
            extract_narration_text_fallback,
            looks_like_structured_output,
        )
        from engine.narration_panels.schemas import MARKER_RE

        if looks_like_structured_output(prose) or MARKER_RE.search(prose):
            prose = extract_narration_text_fallback(prose)
            if not prose:
                return "(No narration block returned.)", {"error": "empty_narration"}
            return prose, {"source": "structured_fallback"}
        parse_diag = {"source": "plain_prose"}
        return prose, parse_diag
    parse_diag = {"error": "empty_narration"}
    return "(No narration block returned.)", parse_diag
