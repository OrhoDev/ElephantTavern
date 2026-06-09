"""
Per-character JSON files: library/characters/<id>.json and worlds/<w>/characters/<id>.json.

Legacy monolithic characters.json is dual-read until migrate_monolithic_if_needed() runs.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from engine.authoring import WORLDS_DIR, list_world_ids

STANDALONE_SLUG = "standalone"
LINK_STUB = {"_link": True}
_LEGACY_MEGA = "characters.json"
_MIGRATION_FLAG = ".migrated_to_per_file"


def library_root() -> Path:
    return WORLDS_DIR.parent / "library"


def library_characters_dir() -> Path:
    p = library_root() / "characters"
    p.mkdir(parents=True, exist_ok=True)
    return p


def library_characters_path() -> Path:
    """Legacy monolithic library path (dual-read / migration source)."""
    p = library_root() / _LEGACY_MEGA
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}", encoding="utf-8")
    return p


def world_characters_dir(world_id: str) -> Path:
    wid = (world_id or "").strip().lower()
    p = WORLDS_DIR / wid / "characters"
    p.mkdir(parents=True, exist_ok=True)
    return p


def world_legacy_characters_path(world_id: str) -> Path:
    return WORLDS_DIR / (world_id or "").strip().lower() / _LEGACY_MEGA


def _safe_char_filename(char_id: str) -> str:
    cid = (char_id or "").strip()
    if not cid:
        raise ValueError("char_id required")
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", cid).strip("_")
    if not safe:
        raise ValueError("invalid char_id")
    return f"{safe}.json"


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _load_legacy_library_map() -> Dict[str, Any]:
    raw = _read_json(library_characters_path())
    return raw if isinstance(raw, dict) else {}


def _load_legacy_world_map(world_id: str) -> Dict[str, Any]:
    raw = _read_json(world_legacy_characters_path(world_id))
    return raw if isinstance(raw, dict) else {}


def is_world_stub_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if not entry:
        return True
    if entry.get("_link") is True and len(entry) <= 2:
        return True
    if len(entry) == 0:
        return True
    return False


def list_library_character_ids() -> List[str]:
    ids: Set[str] = set()
    d = library_characters_dir()
    if d.is_dir():
        for p in d.glob("*.json"):
            if p.name.startswith("."):
                continue
            ids.add(p.stem)
    for k in _load_legacy_library_map():
        ids.add(str(k))
    return sorted(ids)


def list_world_character_ids(world_id: str) -> List[str]:
    wid = (world_id or "").strip().lower()
    ids: Set[str] = set()
    d = world_characters_dir(wid)
    if d.is_dir():
        for p in d.glob("*.json"):
            if p.name.startswith("."):
                continue
            ids.add(p.stem)
    for k in _load_legacy_world_map(wid):
        ids.add(str(k))
    return sorted(ids)


def load_library_character(char_id: str) -> Optional[Dict[str, Any]]:
    cid = (char_id or "").strip()
    if not cid:
        return None
    per_file = _read_json(library_characters_dir() / _safe_char_filename(cid))
    if isinstance(per_file, dict) and per_file:
        return per_file
    legacy = _load_legacy_library_map().get(cid)
    return legacy if isinstance(legacy, dict) else None


def save_library_character(char_id: str, character: Dict[str, Any]) -> None:
    cid = (char_id or "").strip()
    if not cid:
        raise ValueError("char_id required")
    prev = load_library_character(cid) or {}
    merged = {**prev, **character}
    ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
    ns = character.get("state") if isinstance(character.get("state"), dict) else {}
    if ps or ns:
        merged["state"] = {**ps, **ns}
    _write_json(library_characters_dir() / _safe_char_filename(cid), merged)


def load_world_entry(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not wid or not cid:
        return None
    per_file = _read_json(world_characters_dir(wid) / _safe_char_filename(cid))
    if isinstance(per_file, dict):
        return per_file
    legacy = _load_legacy_world_map(wid).get(cid)
    return legacy if isinstance(legacy, dict) else None


def save_world_override(world_id: str, char_id: str, character: Dict[str, Any]) -> None:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    prev = load_world_entry(wid, cid) or {}
    merged = {**prev, **character}
    merged["is_override"] = True
    ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
    ns = character.get("state") if isinstance(character.get("state"), dict) else {}
    if ps or ns:
        merged["state"] = {**ps, **ns}
    _write_json(world_characters_dir(wid) / _safe_char_filename(cid), merged)


def link_world_stub(world_id: str, char_id: str) -> None:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    _write_json(world_characters_dir(wid) / _safe_char_filename(cid), dict(LINK_STUB))


def unlink_world(world_id: str, char_id: str) -> bool:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    removed = False
    pf = world_characters_dir(wid) / _safe_char_filename(cid)
    if pf.is_file():
        pf.unlink()
        removed = True
    legacy_path = world_legacy_characters_path(wid)
    if legacy_path.is_file():
        data = _load_legacy_world_map(wid)
        if cid in data:
            del data[cid]
            _write_json(legacy_path, data)
            removed = True
    return removed


def delete_library_character(char_id: str) -> bool:
    cid = (char_id or "").strip()
    removed = False
    pf = library_characters_dir() / _safe_char_filename(cid)
    if pf.is_file():
        pf.unlink()
        removed = True
    legacy_path = library_characters_path()
    data = _load_legacy_library_map()
    if cid in data:
        del data[cid]
        _write_json(legacy_path, data)
        removed = True
    return removed


def load_character(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    """Merge library base + world override (same semantics as before)."""
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not cid:
        return None

    base_char = load_library_character(cid)

    if wid and wid != STANDALONE_SLUG:
        entry = load_world_entry(wid, cid)
        if isinstance(entry, dict) and entry.get("is_override"):
            return entry
        if isinstance(entry, dict) and not is_world_stub_entry(entry):
            if entry.get("name") or entry.get("personality"):
                return entry

    if isinstance(base_char, dict):
        return base_char
    return None


def worlds_linked_to_character(char_id: str) -> List[str]:
    cid = (char_id or "").strip()
    if not cid:
        return []
    linked: List[str] = []
    for wid in list_world_ids():
        if wid == STANDALONE_SLUG:
            continue
        if cid in list_world_character_ids(wid):
            linked.append(wid)
    return sorted(linked)


def character_link_mode(world_id: str, char_id: str) -> str:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not wid or not cid:
        return "missing"
    if wid == STANDALONE_SLUG:
        return "library" if load_library_character(cid) else "missing"
    entry = load_world_entry(wid, cid)
    if entry is None:
        return "missing"
    if is_world_stub_entry(entry):
        return "stub"
    if entry.get("is_override"):
        return "override"
    return "legacy"


def migrate_monolithic_if_needed() -> Dict[str, Any]:
    """
    Split library/characters.json and worlds/*/characters.json into per-file layout.
    Renames megafiles to characters.json.bak when done.
    """
    flag = library_root() / _MIGRATION_FLAG
    if flag.is_file():
        return {"status": "already_migrated"}

    stats = {"library": 0, "worlds": 0}

    lib_map = _load_legacy_library_map()
    lib_path = library_characters_path()
    if lib_map and lib_path.is_file():
        for cid, cdata in lib_map.items():
            if not isinstance(cdata, dict):
                continue
            target = library_characters_dir() / _safe_char_filename(str(cid))
            if not target.is_file():
                _write_json(target, cdata)
                stats["library"] += 1
        bak = lib_path.with_suffix(".json.bak")
        if not bak.exists():
            shutil.move(str(lib_path), str(bak))
        else:
            lib_path.write_text("{}", encoding="utf-8")

    for wid in list_world_ids():
        wpath = world_legacy_characters_path(wid)
        wmap = _load_legacy_world_map(wid)
        if not wmap or not wpath.is_file():
            continue
        for cid, cdata in wmap.items():
            if not isinstance(cdata, dict):
                continue
            target = world_characters_dir(wid) / _safe_char_filename(str(cid))
            if target.is_file():
                continue
            if not cdata or (len(cdata) == 1 and cdata.get("_link")):
                _write_json(target, dict(LINK_STUB))
            elif cdata.get("is_override") or cdata.get("name"):
                _write_json(target, cdata)
            else:
                _write_json(target, dict(LINK_STUB))
            stats["worlds"] += 1
        bak = wpath.with_suffix(".json.bak")
        if not bak.exists():
            shutil.move(str(wpath), str(bak))
        else:
            wpath.write_text("{}", encoding="utf-8")

    flag.write_text("ok", encoding="utf-8")
    return {"status": "migrated", **stats}
