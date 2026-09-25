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
    row_index_by_id: Dict[str, int] = {}
    for idx, row in enumerate(dialogue_rows):
        if not isinstance(row, dict):
            continue
        did = str(row.get("id") or "").strip()
        if did and did not in row_index_by_id:
            row_index_by_id[did] = idx

    rendered: List[dict] = []
    used_rows: set[int] = set()
    pending = ""
    last_end = 0

    for m in MARKER_RE.finditer(narration_text):
        pending = _join_across_marker(pending, narration_text[last_end : m.start()])
        last_end = m.end()

        marker_id = f"D{m.group(1)}"
        idx = row_index_by_id.get(marker_id)
        if idx is None or idx in used_rows:
            # Unresolvable marker: drop it and keep the surrounding sentence intact.
            logger.warning(
                "dialogue_marker_%s marker_id=%s",
                "missing" if idx is None else "duplicate",
                marker_id,
            )
            continue
        if pending.strip():
            rendered.append({"type": "narration", "text": pending.strip()})
        pending = ""
        d = dialogue_rows[idx]
        rendered.append(
            {
                "type": "dialogue",
                "speaker": str(d.get("speaker") or "").strip(),
                "text": str(d.get("text") or "").strip(),
                "id": marker_id,
            }
        )
        used_rows.add(idx)

    pending = _join_across_marker(pending, narration_text[last_end:])
    if pending.strip():
        rendered.append({"type": "narration", "text": pending.strip()})

    prose_only = MARKER_RE.sub(" ", narration_text)
    for idx, row in enumerate(dialogue_rows):
        if not isinstance(row, dict) or idx in used_rows:
            continue
        did = str(row.get("id") or "").strip()
        text = str(row.get("text") or "").strip()
        if not did or not text or _dialogue_already_in_prose(text, prose_only):
            continue
        rendered.append(
            {
                "type": "dialogue",
                "speaker": str(row.get("speaker") or "").strip(),
                "text": text,
                "id": did,
            }
        )

    return merge_consecutive_narration(rendered)


def _join_across_marker(left: str, right: str) -> str:
    if not left.strip():
        return right
    if not right.strip():
        return left
    if right.lstrip(" \t").startswith("\n"):
        return left.rstrip(" \t") + right.lstrip(" \t")
    lhs, rhs = left.rstrip(" \t"), right.lstrip(" \t")
    if rhs[:1] in ".,;:!?" or lhs.endswith("\n"):
        return lhs + rhs
    return f"{lhs} {rhs}"


_QUOTE_NORMALIZE = str.maketrans({"\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"'})


def _dialogue_already_in_prose(text: str, prose: str) -> bool:
    """True when the narration already carries this line as quoted speech."""
    core = " ".join(text.translate(_QUOTE_NORMALIZE).strip().strip('"').split())
    core = core.rstrip(".,!?;:\u2026 ").lower()
    if not core:
        return False
    hay = " ".join(prose.translate(_QUOTE_NORMALIZE).split()).lower()
    return f'"{core}' in hay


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
        spoken = text
        if len(spoken) >= 2 and spoken[0] in '"\u201c' and spoken[-1] in '"\u201d':
            spoken = spoken[1:-1].strip() or text
        speaker = str(segment.get("speaker") or "").strip()
        if speaker and speaker.lower() != "narrator":
            return f'{speaker}: "{spoken}"'
        return f'"{spoken}"'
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
