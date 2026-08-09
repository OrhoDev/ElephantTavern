"""Segment → play panel dispatch (no string parsing)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.narration_panels.formatters import format_segment_as_legacy_text
from engine.narration_panels.narration_stream import StreamEvent


def segment_to_panel(segment: dict) -> Dict[str, Any]:
    seg_type = str(segment.get("type") or "narration").strip()
    text = str(segment.get("text") or "").strip()
    speaker = str(segment.get("speaker") or "").strip() or None
    panel_id = str(segment.get("id") or "").strip() or None

    if seg_type == "dialogue":
        panel: Dict[str, Any] = {"type": "dialogue", "text": text}
        if speaker:
            panel["speaker"] = speaker
        if panel_id:
            panel["id"] = panel_id
        if segment.get("placeholder"):
            panel["placeholder"] = True
        return panel

    panel = {"type": "narration", "text": text}
    if panel_id:
        panel["id"] = panel_id
    return panel


def segments_to_panels(segments: List[dict]) -> List[Dict[str, Any]]:
    return [segment_to_panel(s) for s in segments if str(s.get("text") or "").strip() or s.get("placeholder")]


def on_stream_event(
    event: StreamEvent,
    *,
    panels: List[Dict[str, Any]],
    legacy_parts: Optional[List[str]] = None,
) -> bool:
    """Append or update panels from a stream event. Returns True when handled."""
    from engine.narration_panels.narration_stream import (
        DialogueFilledEvent,
        MarkerEvent,
        NarrationTextEvent,
    )

    if isinstance(event, NarrationTextEvent):
        text = str(event.text or "")
        if not text:
            return False
        if panels and panels[-1].get("type") == "narration" and not panels[-1].get("placeholder"):
            panels[-1]["text"] = str(panels[-1].get("text") or "") + text
        else:
            panels.append({"type": "narration", "text": text})
        return True

    if isinstance(event, MarkerEvent):
        panels.append(
            {
                "type": "dialogue",
                "speaker": event.speaker_hint,
                "text": "",
                "id": event.id,
                "placeholder": True,
            }
        )
        return True

    if isinstance(event, DialogueFilledEvent):
        for panel in panels:
            if panel.get("id") == event.id and panel.get("type") == "dialogue":
                panel["speaker"] = event.speaker
                panel["text"] = event.text
                panel.pop("placeholder", None)
                if legacy_parts is not None:
                    legacy_parts.append(format_segment_as_legacy_text(panel))
                return True
        panels.append(
            segment_to_panel(
                {
                    "type": "dialogue",
                    "speaker": event.speaker,
                    "text": event.text,
                    "id": event.id,
                }
            )
        )
        if legacy_parts is not None:
            legacy_parts.append(
                format_segment_as_legacy_text(
                    {"type": "dialogue", "speaker": event.speaker, "text": event.text}
                )
            )
        return True

    return False


# Legacy aliases
def beat_to_panel(beat: dict) -> Dict[str, Any]:
    beat_type = str(beat.get("type") or "narration").strip()
    if beat_type in ("action", "thought"):
        return segment_to_panel({"type": "narration", "text": str(beat.get("text") or "").strip()})
    return segment_to_panel(beat)


def beats_to_panels(beats: List[dict]) -> List[Dict[str, Any]]:
    from engine.narration_panels.splice import beats_to_segments

    return segments_to_panels(beats_to_segments(beats))
