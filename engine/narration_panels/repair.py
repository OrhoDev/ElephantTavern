"""Repair and parse narrator structured output (spliced + legacy beats)."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from engine.narration_panels.schemas import (
    BEAT_TYPES,
    MARKER_RE,
    resolve_roster_speaker,
    validate_beats_document,
    validate_narration_document,
)

_KEY_NAMES = ("beats", "narration", "dialogue", "type", "text", "speaker", "id")
_BEAT_BLOCK_RE = re.compile(r"\{([^{}]*)\}", re.DOTALL)
_FENCE_RE = re.compile(r"```[\w-]*[ \t]*\n?(.*?)(?:```|$)", re.DOTALL)
_OBJECT_START_RE = re.compile(r"\{\s*[\"\w]")
_STRUCTURED_KEY_RE = re.compile(r"[\"']?(?:narration|dialogue|beats)[\"']?\.?\s*:", re.IGNORECASE)
_NARRATION_VALUE_RE = re.compile(r'"narration"\s*:\s*"', re.IGNORECASE)
_PARTIAL_MARKER_RE = re.compile(r"\[\[(?:D[^\]]*)?\]?$")
_JSON_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "/": "/", '"': '"', "\\": "\\"}


def extract_json_object_text(raw: str) -> Optional[str]:
    """First top-level JSON object in model output, ignoring code fences and prose around it.

    A truncated object (no balancing brace) is returned from its opening brace to the end
    so repair/salvage can still read the complete fields.
    """
    text = str(raw or "")
    fence = _FENCE_RE.search(text)
    if fence and "{" in fence.group(1):
        text = fence.group(1)
    m = _OBJECT_START_RE.search(text)
    if not m:
        return None
    start = m.start()
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return text[start:].strip()


def narrator_json_looks_truncated(raw: str) -> bool:
    """True when model output looks like JSON cut off before a complete object."""
    text = extract_json_object_text(raw)
    if not text:
        return False
    depth = 0
    in_str = False
    escape = False
    for ch in text:
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
    if depth != 0 or in_str:
        return True
    try:
        json.loads(text)
    except json.JSONDecodeError:
        return True
    return False


def looks_like_structured_output(raw: str) -> bool:
    """True when text is (possibly broken) narrator JSON rather than prose."""
    text = str(raw or "").lstrip()
    if text.startswith(("{", "```")):
        return True
    return bool(_STRUCTURED_KEY_RE.search(text)) and extract_json_object_text(text) is not None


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
    text = extract_json_object_text(raw)
    if not text:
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


def _read_json_string(text: str, start: int) -> str:
    """Decode a JSON string value starting after its opening quote; tolerates truncation."""
    out: List[str] = []
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            nxt = text[i + 1 : i + 2]
            if nxt == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", text[i + 2 : i + 6]):
                out.append(chr(int(text[i + 2 : i + 6], 16)))
                i += 6
                continue
            if nxt:
                out.append(_JSON_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        if ch == '"':
            break
        out.append(ch)
        i += 1
    return "".join(out)


def _salvage_block(block: str) -> Optional[dict]:
    try:
        row = json.loads("{" + block + "}")
    except json.JSONDecodeError:
        row = {}
        for key in ("id", "speaker", "text", "type"):
            m = re.search(rf'"{key}"\s*:\s*"', block)
            if m:
                row[key] = _read_json_string(block, m.end())
    return row if isinstance(row, dict) and row.get("text") else None


def salvage_narration_document(
    raw: str,
    *,
    active_roster: Optional[list] = None,
) -> Optional[Dict[str, Any]]:
    """Best-effort ``{narration, dialogue}`` from malformed or truncated narrator JSON.

    Salvaged rows go through the same roster validation as a clean parse.
    """
    doc = parse_narration_with_repair(raw, active_roster=active_roster)
    if doc:
        return doc
    text = repair_narration_json_text(str(raw or ""))
    m = _NARRATION_VALUE_RE.search(text)
    if not m:
        return None
    narration = _PARTIAL_MARKER_RE.sub("", _read_json_string(text, m.end()).rstrip())
    rows: List[dict] = []
    d_at = text.find('"dialogue"', m.end())
    if d_at >= 0:
        for block in _BEAT_BLOCK_RE.findall(text[d_at:]):
            row = _salvage_block(block)
            if row and row.get("id"):
                rows.append(row)
    validated, _err = validate_narration_document(
        {"narration": narration, "dialogue": rows},
        active_roster=active_roster,
    )
    return validated


def strip_dialogue_markers(text: str, dialogue: Optional[List[dict]] = None) -> str:
    """Replace ``[[Dn:Speaker]]`` tokens with their quoted line when known, else drop them."""
    by_id = {
        str(r.get("id") or "").strip(): str(r.get("text") or "").strip()
        for r in (dialogue or [])
        if isinstance(r, dict)
    }

    def _sub(m: re.Match) -> str:
        line = by_id.get(f"D{m.group(1)}")
        return f' "{line}" ' if line else " "

    out = _PARTIAL_MARKER_RE.sub("", MARKER_RE.sub(_sub, str(text or "")).rstrip())
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    return re.sub(r"[ \t]+\n", "\n", out).strip()


def extract_narration_text_fallback(raw: str, *, active_roster: Optional[list] = None) -> str:
    """Player-safe display text from narrator output that did not validate.

    Never returns JSON syntax or raw dialogue markers: a salvageable document is spliced,
    other JSON yields only its text fields, and prose has its markers stripped.
    """
    from engine.narration_panels.splice import format_narration_document_as_legacy_text

    doc = salvage_narration_document(raw, active_roster=active_roster)
    if doc:
        return format_narration_document_as_legacy_text(doc)

    text = str(raw or "").strip()
    if not looks_like_structured_output(text):
        return strip_dialogue_markers(text)

    parts: List[str] = []
    for block in _BEAT_BLOCK_RE.findall(repair_narration_json_text(text)):
        row = _salvage_block(block)
        if not row:
            continue
        line = strip_dialogue_markers(str(row.get("text") or ""))
        speaker = str(row.get("speaker") or "").strip()
        if speaker and active_roster is not None:
            speaker = resolve_roster_speaker(speaker, active_roster, fuzzy=True) or ""
            if not speaker:
                continue
        if line and str(row.get("type") or "dialogue") == "dialogue" and speaker:
            parts.append(f'{speaker}: "{line}"')
        elif line:
            parts.append(line)
    return "\n\n".join(parts)
