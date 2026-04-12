"""
SillyTavern-style character cards: PNG tEXt / zTXt / iTXt chunks (V2/V3) and flat JSON (V1).
Pure Python — no Pillow.
"""

from __future__ import annotations

import base64
import binascii
import json
import struct
import zlib
from typing import Any, Dict, Optional, Tuple, Union

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class CardParseError(ValueError):
    """Invalid PNG, missing chunks, bad base64/JSON, or missing name."""


def _parse_tEXt_chunk(chunk_data: bytes) -> Optional[Tuple[str, str]]:
    null_pos = chunk_data.find(b"\x00")
    if null_pos < 0:
        return None
    keyword = chunk_data[:null_pos].decode("ascii", errors="ignore")
    value = chunk_data[null_pos + 1 :].decode("latin-1")
    return keyword, value


def _parse_zTXt_chunk(chunk_data: bytes) -> Optional[Tuple[str, str]]:
    """PNG zTXt: keyword\\0 compression_method (0) zlib(deflate) compressed text."""
    null_pos = chunk_data.find(b"\x00")
    if null_pos < 0:
        return None
    keyword = chunk_data[:null_pos].decode("ascii", errors="ignore")
    rest = chunk_data[null_pos + 1 :]
    if len(rest) < 2:
        return None
    if rest[0] != 0:
        return None
    compressed = rest[1:]
    try:
        text = zlib.decompress(compressed).decode("utf-8")
    except Exception:
        return None
    return keyword, text


def _parse_iTXt_chunk(chunk_data: bytes) -> Optional[Tuple[str, str]]:
    """
    PNG iTXt: keyword\\0 compression_flag compression_method lang\\0 trans_kw\\0 text (UTF-8 or zlib).
    """
    i = chunk_data.find(b"\x00")
    if i <= 0:
        return None
    keyword = chunk_data[:i].decode("utf-8", errors="replace")
    pos = i + 1
    if pos + 2 > len(chunk_data):
        return None
    comp_flag = chunk_data[pos]
    comp_meth = chunk_data[pos + 1]
    pos += 2
    j = chunk_data.find(b"\x00", pos)
    if j < 0:
        return None
    pos = j + 1
    j = chunk_data.find(b"\x00", pos)
    if j < 0:
        return None
    pos = j + 1
    text_blob = chunk_data[pos:]
    if comp_flag == 1:
        if comp_meth != 0:
            return None
        try:
            text = zlib.decompress(text_blob).decode("utf-8")
        except Exception:
            return None
    else:
        text = text_blob.decode("utf-8", errors="replace")
    return keyword, text


def extract_png_text_chunks(data: bytes) -> Dict[str, str]:
    """
    Return {keyword: value} for tEXt, zTXt, and iTXt chunks (later chunk wins on duplicate keyword).
    """
    if not data.startswith(PNG_SIGNATURE):
        raise CardParseError("Not a valid PNG file")

    chunks: Dict[str, str] = {}
    offset = 8

    while offset < len(data):
        if offset + 8 > len(data):
            break
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        chunk_type = data[offset + 4 : offset + 8]
        chunk_data = data[offset + 8 : offset + 8 + length]
        offset += 12 + length

        pair: Optional[Tuple[str, str]] = None
        if chunk_type == b"tEXt":
            pair = _parse_tEXt_chunk(chunk_data)
        elif chunk_type == b"zTXt":
            pair = _parse_zTXt_chunk(chunk_data)
        elif chunk_type == b"iTXt":
            pair = _parse_iTXt_chunk(chunk_data)

        if pair:
            kw, val = pair
            if kw:
                chunks[kw] = val

    return chunks


def _b64_decode_json(b64_value: str) -> Dict[str, Any]:
    raw = (b64_value or "").strip().encode("ascii", errors="ignore")
    try:
        pad = (-len(raw)) % 4
        if pad:
            raw += b"=" * pad
        decoded = base64.b64decode(raw, validate=False)
        text = decoded.decode("utf-8")
        obj = json.loads(text)
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise CardParseError(f"Invalid base64 or JSON in character card chunk: {e}") from e
    if not isinstance(obj, dict):
        raise CardParseError("Character card JSON must be an object")
    return obj


def read_character_card_png(png_bytes: bytes) -> Dict[str, Any]:
    """Decode V3 (ccv3) or V2 (chara) embedded JSON from PNG bytes."""
    text_chunks = extract_png_text_chunks(png_bytes)
    for keyword in ("ccv3", "chara"):
        if keyword in text_chunks:
            return _b64_decode_json(text_chunks[keyword])
    raise CardParseError("No character card data found in PNG (missing ccv3/chara in tEXt/zTXt/iTXt)")


def parse_card_json_text(text: str) -> Dict[str, Any]:
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        raise CardParseError(f"Invalid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise CardParseError("Character card JSON must be an object")
    return obj


def is_v1_flat_card(obj: Dict[str, Any]) -> bool:
    """Heuristic: V1 has name at root and no chara_card spec."""
    if "spec" in obj or "spec_version" in obj:
        return False
    if "data" in obj and isinstance(obj["data"], dict) and "name" in obj["data"]:
        return False
    return "name" in obj


def unwrap_card_data(obj: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Return (data_fields_dict, envelope_meta).
    envelope_meta holds spec/spec_version and any non-data keys for provenance.
    """
    if "data" in obj and isinstance(obj["data"], dict):
        meta = {k: v for k, v in obj.items() if k != "data"}
        return dict(obj["data"]), meta
    return dict(obj), {}


def merge_description_to_appearance_background(description: str) -> tuple[str, str]:
    """Split long description: first paragraph → appearance, rest → background."""
    d = (description or "").strip()
    if not d:
        return "Not specified.", ""
    parts = [p.strip() for p in d.split("\n\n") if p.strip()]
    if not parts:
        return d[:2000], ""
    if len(parts) == 1:
        if len(d) < 500:
            return d, ""
        cut = d.find(". ", 200)
        if cut == -1:
            cut = 400
        return d[: cut + 1].strip(), d[cut + 1 :].strip()
    return parts[0][:2000], "\n\n".join(parts[1:])[:8000]


def normalize_card_for_mapping(raw: Dict[str, Any]) -> Dict[str, Any]:
    """
    Produce a flat dict of card fields (data.* merged) plus _envelope, _raw_card.
    """
    data, envelope = unwrap_card_data(raw)
    name = (data.get("name") or "").strip()
    if not name and is_v1_flat_card(raw):
        name = (raw.get("name") or "").strip()
        data = dict(raw)
        envelope = {}
    if not name:
        raise CardParseError("Character card is missing required field: name")

    out = {**data, "_envelope": envelope, "_raw_card": raw}
    return out


def parse_card_source(source: Union[bytes, str, Dict[str, Any]]) -> Dict[str, Any]:
    """
    Accept PNG bytes, path str, .json path str, or dict.
    Returns normalize_card_for_mapping result.
    """
    if isinstance(source, dict):
        return normalize_card_for_mapping(source)

    if isinstance(source, str):
        path = source
        with open(path, "rb") as f:
            blob = f.read()
        lower = path.lower()
        if lower.endswith(".json"):
            obj = parse_card_json_text(blob.decode("utf-8"))
            return normalize_card_for_mapping(obj)
        try:
            raw = read_character_card_png(blob)
        except CardParseError:
            try:
                obj = parse_card_json_text(blob.decode("utf-8"))
                return normalize_card_for_mapping(obj)
            except CardParseError:
                raise CardParseError("File is not a valid PNG card, JSON card, or UTF-8 JSON") from None
        return normalize_card_for_mapping(raw)

    if isinstance(source, bytes):
        if not source.strip():
            raise CardParseError("Empty file")
        if source.startswith(PNG_SIGNATURE):
            raw = read_character_card_png(source)
            return normalize_card_for_mapping(raw)
        try:
            obj = parse_card_json_text(source.decode("utf-8"))
            return normalize_card_for_mapping(obj)
        except (UnicodeDecodeError, CardParseError):
            raise CardParseError("Bytes are not a PNG signature and not valid UTF-8 JSON") from None

    raise CardParseError(f"Unsupported source type: {type(source)}")


def preview_card(source: Union[bytes, str, Dict[str, Any]]) -> Dict[str, Any]:
    """Parse only; return summary for UI (no full original if huge — trim in API if needed)."""
    norm = parse_card_source(source)
    envelope = norm.get("_envelope") or {}
    spec = envelope.get("spec") or ("chara_card_v1" if not envelope else "unknown")
    ver = envelope.get("spec_version", "")
    keys_preview = {
        "name": norm.get("name"),
        "personality": (norm.get("personality") or "")[:200],
        "scenario": (norm.get("scenario") or "")[:200],
        "has_character_book": bool(norm.get("character_book")),
        "tags": norm.get("tags") or [],
        "spec": spec,
        "spec_version": ver,
    }
    return keys_preview
