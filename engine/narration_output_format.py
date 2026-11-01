"""Narrator reply shape: live play uses roster-tagged prose only."""

from __future__ import annotations

from typing import Any, Dict, Optional

NARRATION_OUTPUT_FORMATS = frozenset({"structured_json", "tagged_prose", "legacy_prose"})
DEFAULT_NARRATION_OUTPUT_FORMAT = "tagged_prose"


def normalize_narration_output_format(raw: Any) -> str:
    v = str(raw or "").strip().lower()
    if v in NARRATION_OUTPUT_FORMATS:
        return v
    if v in ("json", "structured", "markers"):
        return "structured_json"
    if v in ("tagged", "tags", "inline_tags"):
        return "tagged_prose"
    if v in ("prose", "legacy"):
        return "legacy_prose"
    return DEFAULT_NARRATION_OUTPUT_FORMAT


def narration_output_format_from_context(context: Optional[dict]) -> str:
    """Live narrator is always tagged prose (marker JSON is import/tests only)."""
    _ = context
    return DEFAULT_NARRATION_OUTPUT_FORMAT


def sync_narration_output_mode(context: Optional[dict]) -> str:
    """Write ``_narration_output_mode`` on context; return normalized format id."""
    ctx = context if isinstance(context, dict) else {}
    fmt = narration_output_format_from_context(ctx)
    mode_map = {
        "structured_json": "structured_json",
        "tagged_prose": "tagged_prose",
        "legacy_prose": "prose",
    }
    ctx["_narration_output_mode"] = mode_map[fmt]
    ctx["narration_output_format"] = fmt
    return fmt


def narration_uses_tagged_prose(context: Optional[dict] = None) -> bool:
    return True
