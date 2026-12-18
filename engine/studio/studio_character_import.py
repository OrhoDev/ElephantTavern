"""
Studio character import: SillyTavern cards and plaintext seeds → library + world overrides.
Uses save_studio_character (same persistence path as the character editor).
"""

from __future__ import annotations

import base64
import json
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from engine.authoring import WORLDS_DIR, slugify, validate_world_slug
from engine.card_ingestor import (
    _parse_character_book_entries,
    _write_lorebook,
    map_card_to_engine_character,
)
from engine.card_parser import CardParseError, PNG_SIGNATURE, read_character_card_png
from engine.studio.library_manager import (
    link_character_to_world,
    save_studio_character,
)
from engine.studio.media_manager import library_portraits_dir, portrait_dir, remove_existing_portrait_variants
from engine.text_format import normalize_opening_message


def _normalize_import_first_message(value: str) -> str:
    return normalize_opening_message(str(value or "").strip())


def extract_chara_from_png(png_bytes: bytes) -> Optional[Dict[str, Any]]:
    """Extract embedded SillyTavern JSON from PNG; None if missing / invalid."""
    if not png_bytes or len(png_bytes) < 8 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    try:
        return read_character_card_png(png_bytes)
    except CardParseError:
        pass
    # Legacy: tEXt "chara" only (user spec) - covered by read_character_card_png for ccv3/chara + zTXt/iTXt
    pos = 8
    while pos < len(png_bytes):
        if pos + 8 > len(png_bytes):
            break
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        chunk_type = png_bytes[pos + 4 : pos + 8].decode("ascii", errors="ignore")
        chunk_data = png_bytes[pos + 8 : pos + 8 + length]
        if chunk_type == "tEXt":
            null_pos = chunk_data.find(b"\x00")
            if null_pos != -1:
                keyword = chunk_data[:null_pos].decode("latin-1")
                text = chunk_data[null_pos + 1 :]
                if keyword == "chara":
                    try:
                        decoded = base64.b64decode(text).decode("utf-8")
                        return json.loads(decoded)
                    except Exception:
                        return None
        pos += 12 + length
    return None


def normalize_card(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize SillyTavern V2 / V3 to a flat import dict (via shared card flatten)."""
    from engine.card_parser import CardParseError, normalize_card_for_mapping

    try:
        flat = normalize_card_for_mapping(raw if isinstance(raw, dict) else {})
    except CardParseError:
        data = raw.get("data", raw) if isinstance(raw.get("data"), dict) else raw
        flat = data if isinstance(data, dict) else {}
    tags = flat.get("tags", [])
    if not isinstance(tags, list):
        tags = []
    envelope = flat.get("_envelope") if isinstance(flat.get("_envelope"), dict) else {}
    raw_card = flat.get("_raw_card") if isinstance(flat.get("_raw_card"), dict) else raw
    spec = str(envelope.get("spec") or raw_card.get("spec") or "V2")
    return {
        "name": str(flat.get("name") or "").strip(),
        "description": str(flat.get("description") or "").strip(),
        "personality": str(flat.get("personality") or "").strip(),
        "scenario": str(flat.get("scenario") or "").strip(),
        "first_message": _normalize_import_first_message(
            str(flat.get("first_mes") or flat.get("first_message") or "").strip()
        ),
        "example_dialogue": str(
            flat.get("mes_example") or flat.get("example_dialogue") or ""
        ).strip(),
        "system_prompt": str(flat.get("system_prompt") or "").strip(),
        "creator_notes": str(flat.get("creator_notes") or "").strip(),
        "tags": [str(t) for t in tags],
        "source_format": spec,
    }


def card_to_character(normalized: Dict[str, Any]) -> Dict[str, Any]:
    """Map normalized card fields → Studio import extras (does not invent ET-only copy)."""
    return {
        "name": normalized["name"],
        "type": "character",
        "first_message": normalized["first_message"],
        "source": f"Imported from SillyTavern {normalized['source_format']}",
        "import_notes": normalized["creator_notes"],
        "tags": normalized["tags"],
    }


def import_character_to_db(
    character_data: Dict[str, Any],
    *,
    studio_character: Dict[str, Any],
    world_id: str,
    char_key: str,
    is_world_scoped: bool,
) -> int:
    """
    Persist imported character via the Studio pipeline (filesystem library + optional world stub).
    `character_data` holds import lineage (source, notes). `studio_character` is the full sheet.
    Optional memory entity id - best-effort; may be 0 if graph has no matching name yet.
    """
    from engine.memory_store import get_entity_id_by_name, set_attribute

    merged = {**studio_character}
    src = character_data.get("source")
    if src:
        merged["import_source"] = str(src)
        merged["meta_import_source"] = str(src)
    notes = character_data.get("import_notes")
    if notes:
        merged["import_notes"] = str(notes)
        merged["meta_import_notes"] = str(notes)
    rr = character_data.get("import_review_recommended")
    if rr is not None:
        merged["import_review_recommended"] = bool(rr)

    wid = (world_id or "standalone").strip().lower() or "standalone"
    save_studio_character("standalone", char_key, merged, is_override=False)
    if is_world_scoped and wid != "standalone":
        link_character_to_world(wid, char_key)

    nm = str(merged.get("name") or character_data.get("name") or "").strip()
    eid = 0
    if nm:
        try:
            resolved = get_entity_id_by_name(nm, world_id=wid)
            if resolved is not None:
                eid = int(resolved)
                if src:
                    try:
                        set_attribute(eid, "meta.import_source", str(src), "text", source="manual")
                    except Exception:
                        pass
                if notes:
                    try:
                        set_attribute(eid, "meta.import_notes", str(notes), "text", source="manual")
                    except Exception:
                        pass
        except Exception:
            eid = 0
    return eid


def _used_char_keys_world(world_id: str) -> Set[str]:
    from engine import character_storage as cs

    keys: Set[str] = {str(k).strip().lower() for k in cs.list_library_character_ids() if str(k).strip()}
    wid = (world_id or "").strip().lower()
    if wid and wid != "standalone":
        keys.update(str(k).strip().lower() for k in cs.list_world_character_ids(wid) if str(k).strip())
    return keys


def allocate_unique_char_key(world_id: str, name_hint: str) -> str:
    base = slugify(name_hint) or "character"
    if not validate_world_slug(base):
        base = "character"
    used = _used_char_keys_world(world_id)
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}_{n}"
        n += 1
    return cand


def _snapshot_named_files(root: Path, char_key: str) -> List[tuple]:
    cid = (char_key or "").strip()
    snaps = []
    if not cid or not root.is_dir():
        return snaps
    for path in root.glob(f"{cid}*"):
        if path.is_file():
            snaps.append((path, path.read_bytes()))
    return snaps


def _restore_lorebook(path: Path, existed: bool, backup: Optional[bytes]) -> None:
    try:
        if existed and backup is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(backup)
        elif path.is_file():
            path.unlink()
    except OSError:
        pass


def _restore_portrait_snapshot(root: Path, char_key: str, snaps: List[tuple]) -> None:
    cid = (char_key or "").strip()
    if cid and root.is_dir():
        for path in list(root.glob(f"{cid}*")):
            if path.is_file():
                try:
                    path.unlink()
                except OSError:
                    pass
    for path, data in snaps:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError:
            pass


def _portrait_ts_url(world_id: str, char_key: str) -> str:
    wid = (world_id or "").strip().lower()
    if wid and wid != "standalone":
        return f"/api/studio/portrait?world_id={wid}&char_id={char_key}"
    return f"/api/studio/portrait?char_id={char_key}"


def _write_card_portrait_png(world_id: str, char_key: str, png_bytes: bytes) -> None:
    remove_existing_portrait_variants(world_id, char_key)
    wid = (world_id or "").strip().lower()
    if wid and wid != "standalone":
        d = portrait_dir(wid)
        dest = d / f"{char_key}.png"
    else:
        d = library_portraits_dir()
        dest = d / f"{char_key}.png"
    with open(dest, "wb") as f:
        f.write(png_bytes)


def import_sillytavern_card_bytes(
    content: bytes,
    world_id: str,
    *,
    char_id: Optional[str] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """
    Parse PNG/JSON card, map to engine character, persist via Studio + optional lorebook + PNG portrait.

    Collision policy: duplicate (allocate a unique id) unless ``overwrite`` is true,
    in which case the existing library record is replaced.
    """
    from engine.card_ingestor import empty_et_fields
    from engine.card_parser import parse_card_source
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    wid = (world_id or "standalone").strip().lower() or "standalone"
    png_bytes: Optional[bytes] = None
    if isinstance(content, bytes) and content.startswith(PNG_SIGNATURE):
        png_bytes = content

    warnings: List[str] = []
    norm = parse_card_source(content)
    raw_card = norm.get("_raw_card") or {}
    envelope = norm.get("_envelope") or {}
    flat = normalize_card(raw_card if isinstance(raw_card, dict) else {})

    char = map_card_to_engine_character(norm, warnings)
    extras = card_to_character(flat)
    if extras.get("tags") and not char.get("tags"):
        char["tags"] = extras["tags"]
    if extras.get("type"):
        char["type"] = extras["type"]

    spec = str(envelope.get("spec") or raw_card.get("spec") or flat.get("source_format") or "V2")
    src_line = f"Imported from SillyTavern {spec}"
    char["import_source"] = src_line
    char["meta_import_source"] = src_line
    notes = (flat.get("creator_notes") or "").strip()
    if notes:
        char["import_notes"] = notes
        char["meta_import_notes"] = notes

    name = (char.get("name") or "").strip()
    if not name:
        raise CardParseError("Character name not found in card")

    used = _used_char_keys_world(wid)
    requested = (char_id or "").strip().lower()
    collision_policy = "created"
    if overwrite:
        cid = requested or slugify(name)
        if not validate_world_slug(cid):
            cid = allocate_unique_char_key(wid, name)
        elif cid in used:
            collision_policy = "replace"
    else:
        if requested and validate_world_slug(requested) and requested not in used:
            cid = requested
        else:
            hint = requested if requested and validate_world_slug(requested) else name
            if slugify(hint) in used:
                collision_policy = "duplicate"
            cid = allocate_unique_char_key(wid, hint)

    empty_fields = empty_et_fields(char)
    lore_entries: List[Dict[str, Any]] = []
    lore_path = WORLDS_DIR / wid / "lorebooks" / f"{cid}.json"
    lore_existed = lore_path.is_file()
    lore_backup = lore_path.read_bytes() if lore_existed else None
    portrait_root = portrait_dir(wid) if wid != "standalone" else library_portraits_dir()
    portrait_backup = _snapshot_named_files(portrait_root, cid)
    wrote_lore = False
    wrote_portrait = False
    try:
        lore_entries = _parse_character_book_entries(norm.get("character_book"), warnings)
        if lore_entries:
            _write_lorebook(wid, cid, lore_entries)
            wrote_lore = True
            char["has_lorebook"] = True
    except Exception as ex:
        warnings.append(f"Lorebook skipped: {ex}")
        char["has_lorebook"] = False
        _restore_lorebook(lore_path, lore_existed, lore_backup)
        wrote_lore = False

    review_required = bool(empty_fields) or any(
        "skipped" in w.lower() or "failed" in w.lower() for w in warnings
    )
    char["import_review_recommended"] = review_required
    char["import_warnings"] = list(warnings)
    char["import_empty_fields"] = empty_fields

    character_data = {
        "name": name,
        "source": src_line,
        "import_notes": notes,
        "import_review_recommended": review_required,
    }
    is_world = wid != "standalone"
    try:
        if png_bytes:
            _write_card_portrait_png(wid, cid, png_bytes)
            wrote_portrait = True
            char["portrait"] = _portrait_ts_url(wid, cid)
        eid = import_character_to_db(
            character_data,
            studio_character=char,
            world_id=wid,
            char_key=cid,
            is_world_scoped=is_world,
        )
    except Exception:
        if wrote_lore:
            _restore_lorebook(lore_path, lore_existed, lore_backup)
        if wrote_portrait:
            _restore_portrait_snapshot(portrait_root, cid, portrait_backup)
        raise
    return {
        "char_id": cid,
        "world_id": wid,
        "character": char,
        "warnings": warnings,
        "entity_id": eid,
        "source": src_line,
        "review_required": review_required,
        "collision_policy": collision_policy,
        "empty_et_fields": empty_fields,
        "lore_count": len(lore_entries),
        "name": name,
    }


def import_from_plaintext_struct(
    text: str,
    world_id: str,
    *,
    api_key_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Architect (run_character_analyst) → Studio character sheet.
    On empty LLM extraction, fall back to background = raw text (user spec fallback).
    """
    from engine.studio.world_authoring import ensure_standalone_world, load_config
    from engine.studio.studio_analyst import resolve_studio_tier, run_character_analyst

    ensure_standalone_world()
    tid = resolve_studio_tier(api_key_override)
    seed = (text or "").strip()
    wid = (world_id or "standalone").strip().lower() or "standalone"
    is_world = wid != "standalone"

    schema_fields: List[str] = []
    try:
        cfg = load_config(wid)
        raw_schema = cfg.get("character_schema") if isinstance(cfg, dict) else []
        if isinstance(raw_schema, list):
            for row in raw_schema:
                if isinstance(row, dict):
                    nm = str(row.get("name") or "").strip()
                    if nm:
                        schema_fields.append(nm)
    except Exception:
        schema_fields = []

    data = run_character_analyst(
        seed,
        wid if is_world else None,
        schema_fields,
        api_key_override=api_key_override,
    )

    fallback_parse = tid == "C" or not any(
        str(data.get(k) or "").strip() for k in ("name", "personality", "background", "first_message")
    )

    personality = str(data.get("personality") or "").strip()
    bg = str(data.get("background") or "").strip()
    if fallback_parse:
        bg = seed[:3000]
        personality = personality or ""

    name = str(data.get("name") or "").strip() or ("Imported Character" if fallback_parse else "")
    if not name:
        name = "Imported Character"

    def _title_case(value: Any, max_len: int = 140) -> str:
        raw = str(value or "").strip()[:max_len]
        if not raw:
            return ""
        return " ".join(part[:1].upper() + part[1:] if part else "" for part in raw.split())

    def _expand_list(values: Any) -> List[str]:
        if not isinstance(values, list):
            return []
        out: List[str] = []
        seen = set()
        for entry in values:
            base = entry
            if isinstance(entry, dict):
                base = entry.get("name") or entry.get("id") or ""
            chunks = re.split(r"[\n,;|•]+|\s(?:and|&)\s", str(base or ""))
            for chunk in chunks:
                val = _title_case(chunk, max_len=140)
                if not val:
                    continue
                key = val.lower()
                if key in seen:
                    continue
                seen.add(key)
                out.append(val)
        return out[:24]

    speaking = str(data.get("speaking_style") or "").strip() or "Natural speech."
    first_mes = _normalize_import_first_message(str(data.get("first_message") or "").strip())
    goals = _expand_list(data.get("goals") or [])
    enemies = _expand_list(data.get("enemies") or [])
    inventory = _expand_list(data.get("inventory") or [])
    base_techniques = _expand_list(data.get("base_techniques") or [])

    src = (
        "Imported from plaintext (parse failed - review required)"
        if fallback_parse
        else "Imported from plaintext"
    )

    char: Dict[str, Any] = {
        "type": "character",
        "name": name,
        "appearance": (bg.split("\n\n")[0] if bg else "")[:2000] or "Not specified.",
        "personality": personality or "Not specified.",
        "speech_style": speaking,
        "background": bg or "Imported from plaintext.",
        "first_message": first_mes,
        "example_dialogue": str(data.get("example_dialogue") or "").strip(),
        "mes_example": str(data.get("example_dialogue") or "").strip(),
        "goals": goals,
        "enemies": enemies,
        "base_techniques": base_techniques,
        "inventory": inventory,
        "import_source": src,
        "meta_import_source": src,
        "import_review_recommended": fallback_parse or not str(data.get("name") or "").strip(),
        "state": {"form": "base", "conditions": [], "unlocked_techniques": [], "relationships": {}},
    }

    wf = data.get("world_fields")
    if isinstance(wf, dict) and wf:
        char["world_fields"] = wf

    rel = data.get("suggested_relationships")
    if isinstance(rel, list) and rel:
        triples = []
        for it in rel:
            if not isinstance(it, dict):
                continue
            p, o = str(it.get("predicate") or "").strip(), str(it.get("object") or "").strip()
            if p and o:
                triples.append({"predicate": p, "object": o})
        if triples:
            char["relationship_triples"] = triples

    cid = allocate_unique_char_key(wid, name)

    character_data = {
        "name": name,
        "source": src,
        "import_notes": "",
        "import_review_recommended": char["import_review_recommended"],
    }
    eid = import_character_to_db(
        character_data,
        studio_character=char,
        world_id=wid,
        char_key=cid,
        is_world_scoped=is_world,
    )
    return {
        "char_id": cid,
        "world_id": wid,
        "character": char,
        "entity_id": eid,
        "source": src,
        "review_required": bool(char["import_review_recommended"]),
        "name": name,
        "warnings": [],
    }
