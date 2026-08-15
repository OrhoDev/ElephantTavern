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
