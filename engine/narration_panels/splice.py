"""Marker-spliced narration reconstruction and pacing checks."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from engine.narration_panels.schemas import MARKER_RE

logger = logging.getLogger(__name__)

# Catches the literal "Dn" marker the model sometimes emits when it treats "Dn"
# as a fixed token instead of "D<number>".  Also catches "DN" (caps variant).
_LITERAL_DN_RE = re.compile(r"\[\[D[nN]:([^\]]*)\]\]")


def normalize_markers(narration: str) -> str:
    """Renumber any literal ``[[Dn:Speaker]]`` markers to ``[[D1:Speaker]]``, etc."""
    counter = 0

    def _replace(m: re.Match) -> str:
        nonlocal counter
        counter += 1
        return f"[[D{counter}:{m.group(1)}]]"

    return _LITERAL_DN_RE.sub(_replace, narration)

SEGMENT_TYPES = frozenset({"narration", "dialogue"})


def extract_narration_chunks(narration: str) -> List[str]:
    """Text segments between dialogue markers."""
    chunks: List[str] = []
    last_end = 0
    for m in MARKER_RE.finditer(str(narration or "")):
        chunk = narration[last_end : m.start()].strip()
        if chunk:
            chunks.append(chunk)
        last_end = m.end()
    tail = str(narration or "")[last_end:].strip()
    if tail:
        chunks.append(tail)
    return chunks


def check_narration_chunk_brevity(narration: str, min_avg_chunk_len: int = 150) -> bool:
    """True when narration chunks between markers are too short on average."""
    chunks = extract_narration_chunks(narration)
    if not chunks:
        return False
    avg_len = sum(len(c) for c in chunks) / len(chunks)
    return avg_len < min_avg_chunk_len


def merge_consecutive_narration(segments: List[dict]) -> List[dict]:
    """Collapse back-to-back narration segments and same-speaker dialogue runs."""
    if not segments:
        return []
    out: List[dict] = []
    for seg in segments:
        seg_type = str(seg.get("type") or "narration").strip()
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        # Merge consecutive narration blocks
        if seg_type == "narration" and out and out[-1].get("type") == "narration":
            prev = out[-1]["text"].rstrip()
            out[-1]["text"] = f"{prev}\n\n{text}" if prev else text
            continue
        # Merge consecutive dialogue lines from the same speaker into one panel
        if seg_type == "dialogue" and out and out[-1].get("type") == "dialogue":
            prev_speaker = str(out[-1].get("speaker") or "").strip().lower()
            this_speaker = str(seg.get("speaker") or "").strip().lower()
            if prev_speaker == this_speaker:
                prev_text = out[-1]["text"].rstrip()
                out[-1]["text"] = f"{prev_text} {text}" if prev_text else text
                continue
        out.append(dict(seg))
    return out


def splice_narration_and_dialogue(narration: str, dialogue: List[dict]) -> List[dict]:
    """
    Split narration on [[Dn:Speaker]] markers and interleave dialogue rows.
    Orphan dialogue lines (no marker) are appended at the end in array order.
    """
    narration_text = normalize_markers(str(narration or ""))
    dialogue_rows = list(dialogue or [])
    # Also renumber any literal "Dn" ids in the dialogue array to match.
    if _LITERAL_DN_RE.search(str(narration or "")):
        for i, row in enumerate(dialogue_rows):
            if isinstance(row, dict) and str(row.get("id") or "").strip() in ("Dn", "DN"):
                dialogue_rows[i] = dict(row, id=f"D{i + 1}")
    dialogue_by_id: Dict[str, dict] = {}
    for row in dialogue_rows:
        if not isinstance(row, dict):
            continue
        did = str(row.get("id") or "").strip()
        if did:
            dialogue_by_id[did] = row

    rendered: List[dict] = []
    used_ids: set[str] = set()
    last_end = 0

    for m in MARKER_RE.finditer(narration_text):
        chunk = narration_text[last_end : m.start()]
        if chunk.strip():
            rendered.append({"type": "narration", "text": chunk.strip()})

        marker_id = f"D{m.group(1)}"
        d = dialogue_by_id.get(marker_id)
        if d is not None:
            rendered.append(
                {
                    "type": "dialogue",
                    "speaker": str(d.get("speaker") or "").strip(),
                    "text": str(d.get("text") or "").strip(),
                    "id": marker_id,
                }
            )
            used_ids.add(marker_id)
        else:
            logger.warning("dialogue_marker_missing marker_id=%s", marker_id)

        last_end = m.end()

    tail = narration_text[last_end:]
    if tail.strip():
        rendered.append({"type": "narration", "text": tail.strip()})

    for row in dialogue_rows:
        if not isinstance(row, dict):
            continue
        did = str(row.get("id") or "").strip()
        if did and did not in used_ids:
            rendered.append(
                {
                    "type": "dialogue",
                    "speaker": str(row.get("speaker") or "").strip(),
                    "text": str(row.get("text") or "").strip(),
                    "id": did,
                }
            )

    return merge_consecutive_narration(rendered)


def beats_to_segments(beats: List[dict]) -> List[dict]:
    """Convert legacy four-type beats[] to narration/dialogue segments."""
    segments: List[dict] = []
    for beat in beats or []:
        if not isinstance(beat, dict):
            continue
        beat_type = str(beat.get("type") or "narration").strip()
        text = str(beat.get("text") or "").strip()
        if not text:
            continue
        speaker = str(beat.get("speaker") or "").strip() or None
        if beat_type == "dialogue":
            seg: Dict[str, Any] = {"type": "dialogue", "text": text}
            if speaker:
                seg["speaker"] = speaker
            segments.append(seg)
        else:
            segments.append({"type": "narration", "text": text})
    return merge_consecutive_narration(segments)


def format_segment_as_legacy_text(segment: dict) -> str:
    """Deterministic legacy punctuation wrapper for one narration segment."""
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
