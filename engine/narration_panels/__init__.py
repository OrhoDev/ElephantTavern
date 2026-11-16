"""Structured narration beats + legacy prose fallback."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.narration_panels.dispatch import (
    segment_to_panel,
    segments_to_panels,
)
from engine.narration_panels.legacy_prose import narration_to_panels as prose_narration_to_panels
from engine.narration_panels.narration_stream import (
    DialogueFilledEvent,
    MarkerEvent,
    NarrationDialogueStreamParser,
    NarrationTextEvent,
    StreamEvent,
)
from engine.narration_panels.repair import parse_narration_with_repair
from engine.narration_panels.schemas import build_narration_schema, validate_patched_panels
from engine.narration_panels.splice import (
    format_narration_document_as_legacy_text,
    format_segment_as_legacy_text,
    format_segments_as_legacy_text,
    splice_narration_and_dialogue,
)

__all__ = [
    "DialogueFilledEvent",
    "MarkerEvent",
    "NarrationDialogueStreamParser",
    "NarrationTextEvent",
    "StreamEvent",
    "build_narration_schema",
    "format_narration_document_as_legacy_text",
    "format_segment_as_legacy_text",
    "format_segments_as_legacy_text",
    "narration_to_panels",
    "panels_from_narration_response",
    "panels_from_tagged_prose",
    "segment_to_panel",
    "segments_to_panels",
    "splice_narration_and_dialogue",
    "try_parse_narration_json",
    "validate_patched_panels",
]


def try_parse_narration_json(
    raw: str,
    *,
    characters: Optional[List[Any]] = None,
) -> Optional[Dict[str, Any]]:
    return parse_narration_with_repair(raw, active_roster=characters or [])


def panels_from_narration_response(
    raw: str,
    *,
    characters: Optional[List[Any]] = None,
) -> Optional[List[Dict[str, Any]]]:
    doc = try_parse_narration_json(raw, characters=characters)
    if doc is None:
        return None
    segments = splice_narration_and_dialogue(doc["narration"], doc["dialogue"])
    return segments_to_panels(segments)


def panels_from_tagged_prose(
    raw: str,
    *,
    characters: Optional[List[Any]] = None,
) -> Optional[List[Dict[str, Any]]]:
    """Split live ``<Name>speech</>`` wire text into play panels."""
    import re

    from engine.narration_panels.tagged_prose import (
        _RESERVED_TAG_NAMES,
        tagged_prose_to_segments,
    )
    from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw

    text = str(raw or "").strip()
    if "<" not in text:
        return None
    roster = [dict(row) for row in (characters or []) if isinstance(row, dict)]
    known = {
        str(row.get("name") or "").strip().lower()
        for row in roster
        if str(row.get("name") or "").strip()
    }
    # If the live roster is thin, still split on names the model already tagged.
    for label in re.findall(r"<\s*([^<>/][^<>]{0,80}?)\s*>", text):
        name = str(label or "").strip()
        if not name or name.lower() in _RESERVED_TAG_NAMES:
            continue
        if name.lower() in known:
            continue
        roster.append({"name": name})
        known.add(name.lower())
    repaired, _ = repair_tagged_narrator_raw(text, roster)
    segments, _ = tagged_prose_to_segments(repaired, active_roster=roster)
    if not any(str(s.get("type") or "") == "dialogue" for s in segments):
        return None
    return segments_to_panels(segments)


def narration_to_panels(
    raw: str,
    *,
    player_name: Optional[str] = None,
    characters: Optional[List[Any]] = None,
    narration_document: Optional[dict] = None,
    segments: Optional[List[dict]] = None,
) -> List[Dict[str, Any]]:
    """
    Prefer marker-spliced document when provided or parseable.
    Falls back to tagged prose, then legacy prose parsing for older rows.
    """
    if segments:
        return segments_to_panels(segments)
    if narration_document:
        segs = splice_narration_and_dialogue(
            narration_document.get("narration", ""),
            narration_document.get("dialogue") or [],
        )
        return segments_to_panels(segs)
    parsed = panels_from_narration_response(raw, characters=characters)
    if parsed is not None:
        return parsed
    tagged = panels_from_tagged_prose(raw, characters=characters)
    if tagged is not None:
        return tagged
    return prose_narration_to_panels(
        raw,
        player_name=player_name,
        characters=characters,
    )
