"""Deterministic legacy punctuation wrappers for narration segments."""

from __future__ import annotations

from typing import List

from engine.narration_panels.splice import splice_narration_and_dialogue


def format_segment_as_legacy_text(segment: dict) -> str:
    seg_type = str(segment.get("type") or "narration").strip()
    text = str(segment.get("text") or "").strip()
    if not text:
        return ""
    if seg_type == "dialogue":
        return f'"{text}"'
    return text


def format_segments_as_legacy_text(segments: List[dict]) -> str:
    """Paragraph-joined legacy text for FTS / export."""
    parts = [format_segment_as_legacy_text(s) for s in segments if str(s.get("text") or "").strip()]
    return "\n\n".join(parts).strip()


def format_narration_document_as_legacy_text(doc: dict) -> str:
    narration = str(doc.get("narration") or "")
    dialogue = doc.get("dialogue") or []
    segments = splice_narration_and_dialogue(narration, dialogue)
    return format_segments_as_legacy_text(segments)
