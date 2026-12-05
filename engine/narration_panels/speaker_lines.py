"""Legacy ``[[Name]] words`` speech lines (no closing tag).

Live play stores ``<Name>words</>``. The narrator prompt shows ``<Name>words</Name>``.
These helpers only accept leftover
bracket beats from older history or a model that copied them.
"""

from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

from engine.narration_panels.schemas import resolve_roster_speaker

_SPEAKER_LINE_RE = re.compile(r"^\[\[([^\[\]\n]{1,80})\]\]\s*(.*)$")


def text_has_speaker_lines(text: str) -> bool:
    for line in str(text or "").splitlines():
        if _SPEAKER_LINE_RE.match(line.strip()):
            return True
    return False


def parse_speaker_lines(
    text: str,
    active_roster: Optional[Sequence[dict]] = None,
) -> Tuple[List[dict], dict]:
    """Split bracket lines into dialogue. Everything else is narration."""
    roster = list(active_roster or [])
    segments: List[dict] = []
    narr_buf: List[str] = []
    warnings: List[str] = []

    def flush_narration() -> None:
        blob = "\n".join(narr_buf).strip()
        narr_buf.clear()
        if blob:
            segments.append({"type": "narration", "text": blob})

    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            flush_narration()
            continue
        match = _SPEAKER_LINE_RE.match(line)
        if not match:
            narr_buf.append(line)
            continue
        label = match.group(1).strip()
        speech = match.group(2).strip()
        speaker = resolve_roster_speaker(label, roster, fuzzy=True) if roster else label
        if not speaker or not speech:
            warnings.append(f"unparsed_speaker_line:{label}")
            narr_buf.append(line)
            continue
        flush_narration()
        previous = segments[-1] if segments else None
        if (
            isinstance(previous, dict)
            and previous.get("type") == "dialogue"
            and previous.get("speaker") == speaker
        ):
            previous["text"] = f"{previous.get('text') or ''} {speech}".strip()
            continue
        segments.append({"type": "dialogue", "speaker": speaker, "text": speech})

    flush_narration()
    return segments, {"warnings": warnings}


def speaker_lines_to_tagged_prose(
    text: str,
    active_roster: Optional[Sequence[dict]] = None,
) -> str:
    """Turn leftover ``[[Name]] words`` into ``<Name>words</>``."""
    from engine.narration_panels.tagged_prose import format_segments_as_tagged_text

    raw = str(text or "")
    if not text_has_speaker_lines(raw):
        return raw.strip()
    segments, _ = parse_speaker_lines(raw, active_roster)
    return format_segments_as_tagged_text(segments)


def format_segments_as_speaker_lines(segments: List[dict]) -> str:
    """Rebuild bracket lines from segments (tests / legacy rows only)."""
    parts: List[str] = []
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        if str(seg.get("type") or "") == "dialogue":
            speaker = str(seg.get("speaker") or "").strip()
            if not speaker:
                parts.append(text)
                continue
            sentences = [bit.strip() for bit in re.split(r"(?<=[.!?])\s+", text) if bit.strip()]
            if len(sentences) <= 1:
                parts.append(f"[[{speaker}]] {text}")
            else:
                parts.extend(f"[[{speaker}]] {bit}" for bit in sentences)
        else:
            parts.append(text)
    return "\n\n".join(parts).strip()
