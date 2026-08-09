"""Repair and parse narrator structured output (spliced + legacy beats)."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from engine.narration_panels.schemas import BEAT_TYPES, validate_beats_document, validate_narration_document

_KEY_NAMES = ("beats", "narration", "dialogue", "type", "text", "speaker", "id")
_BEAT_BLOCK_RE = re.compile(r"\{([^{}]*)\}", re.DOTALL)


def _normalize_dotted_keys(text: str) -> str:
    out = text
    for key in _KEY_NAMES:
        out = re.sub(
            rf"\b{key}\.\s*:",
            f'"{key}":',
            out,
            flags=re.IGNORECASE,
        )
    return out


def _quote_bare_enum_values(text: str) -> str:
    out = text
    for beat_type in BEAT_TYPES:
        out = re.sub(
            rf':\s*"?{beat_type}\.?"?\s*([,}}\]])',
            rf': "{beat_type}"\1',
            out,
            flags=re.IGNORECASE,
        )
    return out


def _strip_trailing_periods_on_quoted_strings(text: str) -> str:
    return re.sub(r':\s*"([^"]+?)\."\s*([,}}\]])', r': "\1"\2', text)


def repair_narration_json_text(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return text
    text = _normalize_dotted_keys(text)
    text = _quote_bare_enum_values(text)
    text = _strip_trailing_periods_on_quoted_strings(text)
    return text


def parse_narration_with_repair(
    raw: str,
    *,
    active_roster: Optional[list] = None,
) -> Optional[Dict[str, Any]]:
    """Try spliced document, repaired JSON, then legacy beats[] conversion."""
    text = str(raw or "").strip()
    if not text or text.startswith("[") or text.startswith("API Error"):
        return None

    for candidate in (text, repair_narration_json_text(text)):
        try:
            doc = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(doc, dict) and "narration" in doc:
            validated, err = validate_narration_document(doc, active_roster=active_roster)
            if not err:
                return validated
        if isinstance(doc, dict) and "beats" in doc:
            beats, err = validate_beats_document(doc, active_roster=active_roster)
            if not err and beats:
                return _beats_to_narration_document(beats)

    return None


def _beats_to_narration_document(beats: List[dict]) -> Dict[str, Any]:
    """Convert legacy beats[] into marker-spliced document shape."""
    narration_parts: List[str] = []
    dialogue: List[dict] = []
    d_idx = 0

    for beat in beats:
        beat_type = str(beat.get("type") or "narration").strip()
        text = str(beat.get("text") or "").strip()
        if not text:
            continue
        if beat_type == "dialogue":
            d_idx += 1
            did = f"D{d_idx}"
            speaker = str(beat.get("speaker") or "").strip()
            narration_parts.append(f"[[{did}:{speaker}]]")
            dialogue.append({"id": did, "speaker": speaker, "text": text})
        else:
            if narration_parts and not narration_parts[-1].endswith(" "):
                narration_parts.append(" ")
            narration_parts.append(text)

    return {"narration": "".join(narration_parts).strip(), "dialogue": dialogue}


def parse_beats_with_repair(
    raw: str,
    *,
    active_roster: Optional[list] = None,
) -> Optional[List[dict]]:
    """Legacy API — returns beats list from old or converted documents."""
    doc = parse_narration_with_repair(raw, active_roster=active_roster)
    if doc is None:
        text = str(raw or "").strip()
        try:
            parsed = json.loads(text)
            beats, err = validate_beats_document(parsed, active_roster=active_roster)
            if not err:
                return beats
        except json.JSONDecodeError:
            pass
        return _parse_pseudo_beats_document(text, active_roster=active_roster)

    from engine.narration_panels.splice import splice_narration_and_dialogue

    return splice_narration_and_dialogue(doc["narration"], doc["dialogue"])


def _parse_pseudo_beat_block(block: str, *, roster_names: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    beat: Dict[str, Any] = {}
    type_m = re.search(
        r"type\.?\s*:\s*(narration|action|dialogue|thought)\.?",
        block,
        re.IGNORECASE,
    )
    if not type_m:
        return None
    beat_type = type_m.group(1).lower()
    beat["type"] = beat_type

    speaker_m = re.search(r"speaker\.?\s*:\s*(.+?)(?:\s*,\s*text\.|\s*$)", block, re.IGNORECASE | re.DOTALL)
    if speaker_m:
        speaker = speaker_m.group(1).strip().strip('"').strip("'").rstrip(".").strip()
        if speaker:
            beat["speaker"] = speaker

    text_m = re.search(r"text\.?\s*:\s*(.+)", block, re.IGNORECASE | re.DOTALL)
    if not text_m:
        return None
    text_val = text_m.group(1).strip()
    text_val = re.sub(r"\s*,\s*$", "", text_val).strip()
    if not text_val:
        return None
    beat["text"] = text_val

    if beat_type != "narration" and not beat.get("speaker") and roster_names:
        for name in sorted(roster_names, key=len, reverse=True):
            if text_val.lower().startswith(name.lower()):
                beat["speaker"] = name
                break

    return beat


def _parse_pseudo_beats_document(text: str, *, active_roster: Optional[list] = None) -> Optional[List[dict]]:
    roster_names = []
    for row in active_roster or []:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm:
                roster_names.append(nm)

    blocks = _BEAT_BLOCK_RE.findall(text)
    if not blocks:
        return None

    beats: List[dict] = []
    for block in blocks:
        if "type" not in block.lower():
            continue
        beat = _parse_pseudo_beat_block(block, roster_names=roster_names)
        if beat:
            beats.append(beat)

    if not beats:
        return None
    validated, err = validate_beats_document({"beats": beats}, active_roster=active_roster)
    if err:
        return None
    return validated


def extract_narration_text_fallback(raw: str) -> str:
    """Last-resort display text from malformed structured output."""
    doc = parse_narration_with_repair(raw)
    if doc:
        from engine.narration_panels.formatters import format_narration_document_as_legacy_text

        return format_narration_document_as_legacy_text(doc)

    texts: List[str] = []
    for block in _BEAT_BLOCK_RE.findall(str(raw or "")):
        text_m = re.search(r"text\.?\s*:\s*(.+)", block, re.IGNORECASE | re.DOTALL)
        if not text_m:
            continue
        val = re.sub(r"\s*,\s*$", "", text_m.group(1).strip()).strip()
        if val:
            texts.append(val)
    narr_m = re.search(r'"narration"\s*:\s*"(.+?)"\s*,\s*"dialogue"', str(raw or ""), re.DOTALL)
    if narr_m:
        return narr_m.group(1).replace("\\n", "\n").replace('\\"', '"')
    return "\n\n".join(texts)


# Legacy alias
extract_beats_text_fallback = extract_narration_text_fallback
repair_beats_json_text = repair_narration_json_text
