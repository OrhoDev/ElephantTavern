"""
Global Library operations for ElephantTavern.

Techniques and tracks are first-class library entities stored under ``library/``.
Worlds and characters hold *reference lists* - arrays of IDs pointing into the
library.  Link / unlink helpers keep ``used_by`` in sync.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.paths import data_root

ROOT_DIR = data_root()
LIBRARY_DIR = ROOT_DIR / "library"
TECHNIQUES_FILE = LIBRARY_DIR / "techniques.json"
TECHNIQUES_MEDIA_DIR = LIBRARY_DIR / "techniques"
TRACKS_DIR = LIBRARY_DIR / "tracks"
TRACKS_META_FILE = TRACKS_DIR / "metadata.json"
ITEMS_FILE = LIBRARY_DIR / "items.json"
ITEMS_MEDIA_DIR = LIBRARY_DIR / "items"
STATUS_FILE = LIBRARY_DIR / "status.json"
STATUS_MEDIA_DIR = LIBRARY_DIR / "status"
META_FILE = ROOT_DIR / "elephantavern.json"

from engine.authoring import WORLDS_DIR

TRACK_AUDIO_EXT = {".mp3", ".wav", ".ogg", ".flac"}

_SAFE_ITEM_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


def _is_safe_item_id(item_id: str) -> bool:
    return bool(_SAFE_ITEM_ID_RE.match(str(item_id or "").strip()))


def slugify_id(name: str) -> str:
    """Turn a display name into a kebab-case ID."""
    s = (name or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "unnamed"


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _read_meta() -> dict:
    return _read_json(META_FILE)


def _write_meta(data: dict) -> None:
    _write_json(META_FILE, data)


def ensure_library() -> None:
    """Create the library directory scaffold if it doesn't exist."""
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    TRACKS_DIR.mkdir(parents=True, exist_ok=True)
    if not TECHNIQUES_FILE.is_file():
        _write_json(TECHNIQUES_FILE, {})
    if not TRACKS_META_FILE.is_file():
        _write_json(TRACKS_META_FILE, {})
    if not ITEMS_FILE.is_file():
        _write_json(ITEMS_FILE, {})
    if not STATUS_FILE.is_file():
        _write_json(STATUS_FILE, {})
    ITEMS_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    TECHNIQUES_MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def _load_world_config(world_id: str) -> dict:
    p = WORLDS_DIR / world_id / "config.json"
    return _read_json(p)


def _save_world_config(world_id: str, cfg: dict) -> None:
    p = WORLDS_DIR / world_id / "config.json"
    _write_json(p, cfg)


def _load_characters_file(world_id: str) -> dict:
    from engine import character_storage as cs
    from engine.studio.library_manager import load_character

    out: dict = {}
    for cid in cs.list_world_character_ids(world_id):
        c = load_character(world_id, cid)
        if isinstance(c, dict) and c:
            out[cid] = c
    return out


def _save_characters_file(world_id: str, data: dict) -> None:
    from engine import character_storage as cs

    wid = (world_id or "").strip().lower()
    for char_id, c in data.items():
        if not isinstance(c, dict) or not c:
            continue
        if c.get("is_override"):
            cs.save_world_override(wid, str(char_id), c)
        else:
            cs.save_library_character(str(char_id), c)


def _load_all_techniques() -> dict:
    return _read_json(TECHNIQUES_FILE)


def _save_all_techniques(data: dict) -> None:
    _write_json(TECHNIQUES_FILE, data)


def list_techniques() -> List[dict]:
    """Return all techniques as a list of dicts."""
    all_t = _load_all_techniques()
    out = []
    for tid, t in all_t.items():
        entry = dict(t)
        entry["id"] = tid
        if not entry.get("image"):
            icon = technique_icon_dir(tid)
            for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                if (icon / f"icon{ext}").is_file():
                    entry["image"] = f"/api/library/techniques/{tid}/icon"
                    break
        out.append(entry)
    return out


def get_technique(technique_id: str) -> Optional[dict]:
    all_t = _load_all_techniques()
    t = all_t.get(technique_id)
    if t is None:
        return None
    entry = dict(t)
    entry["id"] = technique_id
    if not entry.get("image"):
        icon = technique_icon_dir(technique_id)
        for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            if (icon / f"icon{ext}").is_file():
                entry["image"] = f"/api/library/techniques/{technique_id}/icon"
                break
    return entry


def technique_icon_dir(technique_id: str) -> Path:
    if not _is_safe_item_id(technique_id):
        raise ValueError(f"invalid technique id: {technique_id!r}")
    TECHNIQUES_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    return TECHNIQUES_MEDIA_DIR / technique_id


def save_technique_icon(technique_id: str, data: bytes, filename: str) -> str:
    """Write technique icon bytes; returns API URL path."""
    from engine.studio.media_manager import detect_image_ext, remove_existing_technique_icon_variants

    all_t = _load_all_techniques()
    if technique_id not in all_t:
        raise KeyError(f"Technique '{technique_id}' not found")
    ext = detect_image_ext(data, filename or "")
    icon_dir = technique_icon_dir(technique_id)
    icon_dir.mkdir(parents=True, exist_ok=True)
    remove_existing_technique_icon_variants(technique_id)
    dest = icon_dir / f"icon{ext}"
    with open(dest, "wb") as f:
        f.write(data)
    url = f"/api/library/techniques/{technique_id}/icon"
    entry = all_t[technique_id]
    entry["image"] = url
    all_t[technique_id] = entry
    _save_all_techniques(all_t)
    return url


def find_technique_icon_path(technique_id: str) -> Optional[Path]:
    if not _is_safe_item_id(technique_id):
        return None
    try:
        icon_dir = technique_icon_dir(technique_id)
        resolved_dir = icon_dir.resolve()
        resolved_base = TECHNIQUES_MEDIA_DIR.resolve()
        if resolved_dir != resolved_base and resolved_base not in resolved_dir.parents:
            return None
    except (OSError, ValueError):
        return None
    if not icon_dir.is_dir():
        return None
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        p = icon_dir / f"icon{ext}"
        if p.is_file():
            try:
                if TECHNIQUES_MEDIA_DIR.resolve() not in p.resolve().parents:
                    return None
            except OSError:
                return None
            return p
    return None


def create_technique(data: dict) -> dict:
    """Create a new technique in the global library. Returns the created entry."""
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Technique name is required")
    tid = data.get("id") or slugify_id(name)
    all_t = _load_all_techniques()
    base_id = tid
    counter = 2
    while tid in all_t:
        tid = f"{base_id}-{counter}"
        counter += 1
    from engine.catalog_text import compile_technique_description

    desc = compile_technique_description({**data, "name": name})
    entry = {
        "id": tid,
        "name": name,
        "description": desc,
        "cost": (data.get("cost") or "").strip(),
        "requirements": (data.get("requirements") or "").strip(),
        "tags": list(data.get("tags") or []),
        "used_by": list(data.get("used_by") or []),
    }
    from engine.technique_mechanics import normalize_mechanics

    if "mechanics" in data and data.get("mechanics") is not None:
        entry["mechanics"] = normalize_mechanics(data.get("mechanics"))
    icon_name = (data.get("icon_name") or "").strip()
    if icon_name:
        entry["icon_name"] = icon_name
    all_t[tid] = entry
    _save_all_techniques(all_t)
    try:
        technique_icon_dir(tid).mkdir(parents=True, exist_ok=True)
    except ValueError:
        pass
    return entry


def update_technique(technique_id: str, patch: dict) -> dict:
    """Partial update of an existing technique."""
    all_t = _load_all_techniques()
    if technique_id not in all_t:
        raise KeyError(f"Technique '{technique_id}' not found")
    entry = all_t[technique_id]
    for key in ("name", "description", "cost", "requirements"):
        if key in patch:
            if key == "description":
                from engine.catalog_text import compile_technique_description

                entry[key] = compile_technique_description({**entry, "description": patch[key], "name": entry.get("name")})
            else:
                entry[key] = (patch[key] or "").strip() if isinstance(patch[key], str) else patch[key]
    if "tags" in patch:
        entry["tags"] = list(patch["tags"] or [])
    if "icon_name" in patch:
        name_icon = (patch.get("icon_name") or "").strip()
        if name_icon:
            entry["icon_name"] = name_icon
        else:
            entry.pop("icon_name", None)
    if "mechanics" in patch:
        from engine.technique_mechanics import normalize_mechanics

        if patch.get("mechanics") is None:
            entry.pop("mechanics", None)
        else:
            entry["mechanics"] = normalize_mechanics(patch.get("mechanics"))
    entry["id"] = technique_id
    all_t[technique_id] = entry
    _save_all_techniques(all_t)
    return get_technique(technique_id) or entry


def delete_technique(technique_id: str, force: bool = False) -> dict:
    """Delete a technique. If used_by is non-empty and force=False, return a blocked response."""
    all_t = _load_all_techniques()
    if technique_id not in all_t:
        raise KeyError(f"Technique '{technique_id}' not found")
    entry = all_t[technique_id]
    used_by = list(entry.get("used_by") or [])
    if used_by and not force:
        return {
            "blocked": True,
            "used_by": used_by,
            "message": f"Used by {len(used_by)} world(s). Unlink first or force delete.",
        }
    # Force delete - clean up all references
    if used_by:
        for ref in used_by:
            _remove_technique_ref_from_world(ref, technique_id)
        _remove_technique_ref_from_all_characters(technique_id)
    try:
        icon_dir = technique_icon_dir(technique_id)
        if icon_dir.is_dir():
            shutil.rmtree(icon_dir, ignore_errors=True)
    except ValueError:
        pass
    del all_t[technique_id]
    _save_all_techniques(all_t)
    return {"deleted": True, "id": technique_id}


def link_technique(technique_id: str, world_id: Optional[str] = None,
                   char_id: Optional[str] = None, char_world: Optional[str] = None) -> dict:
    """Link a technique to a world or character. Idempotent."""
    all_t = _load_all_techniques()
    if technique_id not in all_t:
        raise KeyError(f"Technique '{technique_id}' not found")
    entry = all_t[technique_id]
    used_by = list(entry.get("used_by") or [])

    if world_id:
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("techniques") or [])
        if technique_id not in refs:
            refs.append(technique_id)
            cfg["techniques"] = refs
            _save_world_config(world_id, cfg)
        if world_id not in used_by:
            used_by.append(world_id)

    if char_id and char_world:
        chars = _load_characters_file(char_world)
        c = chars.get(char_id)
        if c and isinstance(c, dict):
            bt = list(c.get("base_techniques") or [])
            if technique_id not in bt:
                bt.append(technique_id)
                c["base_techniques"] = bt
                chars[char_id] = c
                _save_characters_file(char_world, chars)
        ref_key = f"{char_world}:{char_id}"
        if ref_key not in used_by and char_world not in used_by:
            if char_world not in used_by:
                used_by.append(char_world)

    entry["used_by"] = used_by
    all_t[technique_id] = entry
    _save_all_techniques(all_t)
    return entry


def unlink_technique(technique_id: str, world_id: Optional[str] = None,
                     char_id: Optional[str] = None, char_world: Optional[str] = None) -> dict:
    """Unlink a technique from a world or character."""
    all_t = _load_all_techniques()
    if technique_id not in all_t:
        raise KeyError(f"Technique '{technique_id}' not found")
    entry = all_t[technique_id]
    used_by = list(entry.get("used_by") or [])

    if world_id:
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("techniques") or [])
        if technique_id in refs:
            refs.remove(technique_id)
            cfg["techniques"] = refs
            _save_world_config(world_id, cfg)
        # Only remove from used_by if no characters in this world reference it
        still_used = _world_still_uses_technique(world_id, technique_id)
        if not still_used and world_id in used_by:
            used_by.remove(world_id)

    if char_id and char_world:
        chars = _load_characters_file(char_world)
        c = chars.get(char_id)
        if c and isinstance(c, dict):
            bt = list(c.get("base_techniques") or [])
            if technique_id in bt:
                bt.remove(technique_id)
                c["base_techniques"] = bt
                chars[char_id] = c
                _save_characters_file(char_world, chars)
        cfg = _load_world_config(char_world)
        world_refs = list(cfg.get("techniques") or [])
        char_still = _world_still_uses_technique(char_world, technique_id)
        if technique_id not in world_refs and not char_still and char_world in used_by:
            used_by.remove(char_world)

    entry["used_by"] = used_by
    all_t[technique_id] = entry
    _save_all_techniques(all_t)
    return entry


def _world_still_uses_technique(world_id: str, technique_id: str) -> bool:
    """Check if any character in a world still references a technique."""
    chars = _load_characters_file(world_id)
    for cdata in chars.values():
        if not isinstance(cdata, dict):
            continue
        bt = cdata.get("base_techniques") or []
        if technique_id in bt:
            return True
    cfg = _load_world_config(world_id)
    return technique_id in (cfg.get("techniques") or [])


def _remove_technique_ref_from_world(world_id: str, technique_id: str) -> None:
    """Remove a technique reference from a world's config."""
    cfg = _load_world_config(world_id)
    refs = list(cfg.get("techniques") or [])
    if technique_id in refs:
        refs.remove(technique_id)
        cfg["techniques"] = refs
        _save_world_config(world_id, cfg)


def _remove_technique_ref_from_all_characters(technique_id: str) -> None:
    """Remove a technique reference from all characters across all worlds."""
    if not WORLDS_DIR.is_dir():
        return
    for wdir in WORLDS_DIR.iterdir():
        if not wdir.is_dir():
            continue
        cp = wdir / "characters.json"
        if not cp.is_file():
            continue
        try:
            with open(cp, "r", encoding="utf-8") as f:
                chars = json.load(f)
        except Exception:
            continue
        changed = False
        for ckey, cdata in chars.items():
            if not isinstance(cdata, dict):
                continue
            bt = cdata.get("base_techniques")
            if isinstance(bt, list) and technique_id in bt:
                bt.remove(technique_id)
                cdata["base_techniques"] = bt
                changed = True
        if changed:
            _write_json(cp, chars)


def _load_all_items() -> dict:
    return _read_json(ITEMS_FILE)


def _save_all_items(data: dict) -> None:
    _write_json(ITEMS_FILE, data)


def item_icon_dir(item_id: str) -> Path:
    if not _is_safe_item_id(item_id):
        raise ValueError(f"invalid item id: {item_id!r}")
    return ITEMS_MEDIA_DIR / item_id


def list_items() -> List[dict]:
    all_i = _load_all_items()
    out = []
    for iid, it in all_i.items():
        entry = dict(it)
        entry["id"] = iid
        if not entry.get("image"):
            icon = item_icon_dir(iid)
            for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                if (icon / f"icon{ext}").is_file():
                    entry["image"] = f"/api/library/items/{iid}/icon"
                    break
        out.append(entry)
    return out


def get_item(item_id: str) -> Optional[dict]:
    all_i = _load_all_items()
    it = all_i.get(item_id)
    if it is None:
        return None
    entry = dict(it)
    entry["id"] = item_id
    if not entry.get("image"):
        icon = item_icon_dir(item_id)
        for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            if (icon / f"icon{ext}").is_file():
                entry["image"] = f"/api/library/items/{item_id}/icon"
                break
    return entry


def create_item(data: dict) -> dict:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Item name is required")
    iid = data.get("id") or slugify_id(name)
    all_i = _load_all_items()
    base_id = iid
    counter = 2
    while iid in all_i:
        iid = f"{base_id}-{counter}"
        counter += 1
    attrs = data.get("attributes")
    if not isinstance(attrs, dict):
        attrs = {}
    entry = {
        "id": iid,
        "name": name,
        "description": (data.get("description") or "").strip(),
        "prompt_blurb": (data.get("prompt_blurb") or "").strip(),
        "tags": list(data.get("tags") or []),
        "slot": (data.get("slot") or "").strip(),
        "effects": (data.get("effects") or "").strip(),
        "attributes": attrs,
        "stackable": bool(data.get("stackable", True)),
        "default_qty": max(1, int(data.get("default_qty") or 1)),
        "used_by": list(data.get("used_by") or []),
    }
    icon_name = (data.get("icon_name") or "").strip()
    if icon_name:
        entry["icon_name"] = icon_name
    all_i[iid] = entry
    _save_all_items(all_i)
    item_icon_dir(iid).mkdir(parents=True, exist_ok=True)
    return entry


def update_item(item_id: str, patch: dict) -> dict:
    all_i = _load_all_items()
    if item_id not in all_i:
        raise KeyError(f"Item '{item_id}' not found")
    entry = all_i[item_id]
    for key in ("name", "description", "prompt_blurb", "slot", "effects"):
        if key in patch:
            entry[key] = (patch[key] or "").strip() if isinstance(patch[key], str) else patch[key]
    if "tags" in patch:
        entry["tags"] = list(patch["tags"] or [])
    if "attributes" in patch and isinstance(patch["attributes"], dict):
        entry["attributes"] = dict(patch["attributes"])
    if "stackable" in patch:
        entry["stackable"] = bool(patch["stackable"])
    if "default_qty" in patch:
        try:
            entry["default_qty"] = max(1, int(patch["default_qty"]))
        except (TypeError, ValueError):
            pass
    if "icon_name" in patch:
        name_icon = (patch.get("icon_name") or "").strip()
        if name_icon:
            entry["icon_name"] = name_icon
        else:
            entry.pop("icon_name", None)
    entry["id"] = item_id
    all_i[item_id] = entry
    _save_all_items(all_i)
    return get_item(item_id) or entry


def delete_item(item_id: str, force: bool = False) -> dict:
    all_i = _load_all_items()
    if item_id not in all_i:
        raise KeyError(f"Item '{item_id}' not found")
    entry = all_i[item_id]
    used_by = list(entry.get("used_by") or [])
    if used_by and not force:
        return {
            "blocked": True,
            "used_by": used_by,
            "message": f"Used by {len(used_by)} world(s). Unlink first or force delete.",
        }
    if used_by:
        for ref in used_by:
            _remove_item_ref_from_world(ref, item_id)
        _remove_item_ref_from_all_characters(item_id)
    icon_dir = item_icon_dir(item_id)
    if icon_dir.is_dir():
        shutil.rmtree(icon_dir, ignore_errors=True)
    del all_i[item_id]
    _save_all_items(all_i)
    return {"deleted": True, "id": item_id}


def link_item(
    item_id: str,
    world_id: Optional[str] = None,
    char_id: Optional[str] = None,
    char_world: Optional[str] = None,
) -> dict:
    all_i = _load_all_items()
    if item_id not in all_i:
        raise KeyError(f"Item '{item_id}' not found")
    entry = all_i[item_id]
    used_by = list(entry.get("used_by") or [])
    lib_entry = get_item(item_id) or entry
    default_qty = max(1, int(lib_entry.get("default_qty") or 1))

    if world_id:
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("items") or [])
        if item_id not in refs:
            refs.append(item_id)
            cfg["items"] = refs
            _save_world_config(world_id, cfg)
        if world_id not in used_by:
            used_by.append(world_id)

    if char_id and char_world:
        chars = _load_characters_file(char_world)
        c = chars.get(char_id)
        if c and isinstance(c, dict):
            inv = list(c.get("inventory") or [])
            if not any(
                isinstance(x, dict) and str(x.get("id") or "") == item_id
                for x in inv
            ):
                inv.append({"id": item_id, "qty": default_qty})
                c["inventory"] = inv
                chars[char_id] = c
                _save_characters_file(char_world, chars)
        if char_world not in used_by:
            used_by.append(char_world)

    entry["used_by"] = used_by
    all_i[item_id] = entry
    _save_all_items(all_i)
    return get_item(item_id) or entry


def unlink_item(
    item_id: str,
    world_id: Optional[str] = None,
    char_id: Optional[str] = None,
    char_world: Optional[str] = None,
) -> dict:
    all_i = _load_all_items()
    if item_id not in all_i:
        raise KeyError(f"Item '{item_id}' not found")
    entry = all_i[item_id]
    used_by = list(entry.get("used_by") or [])

    if world_id:
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("items") or [])
        if item_id in refs:
            refs.remove(item_id)
            cfg["items"] = refs
            _save_world_config(world_id, cfg)
        still_used = _world_still_uses_item(world_id, item_id)
        if not still_used and world_id in used_by:
            used_by.remove(world_id)

    if char_id and char_world:
        chars = _load_characters_file(char_world)
        c = chars.get(char_id)
        if c and isinstance(c, dict):
            inv = list(c.get("inventory") or [])
            new_inv = [
                x for x in inv
                if not (isinstance(x, dict) and str(x.get("id") or "") == item_id)
            ]
            if new_inv != inv:
                c["inventory"] = new_inv
                chars[char_id] = c
                _save_characters_file(char_world, chars)
        cfg = _load_world_config(char_world)
        world_refs = list(cfg.get("items") or [])
        char_still = _world_still_uses_item(char_world, item_id)
        if item_id not in world_refs and not char_still and char_world in used_by:
            used_by.remove(char_world)

    entry["used_by"] = used_by
    all_i[item_id] = entry
    _save_all_items(all_i)
    return get_item(item_id) or entry


def _world_still_uses_item(world_id: str, item_id: str) -> bool:
    chars = _load_characters_file(world_id)
    for cdata in chars.values():
        if not isinstance(cdata, dict):
            continue
        inv = cdata.get("inventory") or []
        for it in inv:
            if isinstance(it, dict) and str(it.get("id") or "") == item_id:
                return True
            if isinstance(it, str) and slugify_id(it) == item_id:
                return True
    cfg = _load_world_config(world_id)
    return item_id in (cfg.get("items") or [])


def _remove_item_ref_from_world(world_id: str, item_id: str) -> None:
    cfg = _load_world_config(world_id)
    refs = list(cfg.get("items") or [])
    if item_id in refs:
        refs.remove(item_id)
        cfg["items"] = refs
        _save_world_config(world_id, cfg)


def _remove_item_ref_from_all_characters(item_id: str) -> None:
    if not WORLDS_DIR.is_dir():
        return
    for wdir in WORLDS_DIR.iterdir():
        if not wdir.is_dir():
            continue
        cp = wdir / "characters.json"
        if not cp.is_file():
            continue
        try:
            with open(cp, "r", encoding="utf-8") as f:
                chars = json.load(f)
        except Exception:
            continue
        changed = False
        for ckey, cdata in chars.items():
            if not isinstance(cdata, dict):
                continue
            inv = cdata.get("inventory")
            if not isinstance(inv, list):
                continue
            new_inv = [
                x for x in inv
                if not (isinstance(x, dict) and str(x.get("id") or "") == item_id)
            ]
            if new_inv != inv:
                cdata["inventory"] = new_inv
                changed = True
        if changed:
            _write_json(cp, chars)


def save_item_icon(item_id: str, data: bytes, filename: str) -> str:
    """Write item icon bytes; returns API URL path."""
    from engine.studio.media_manager import detect_image_ext, remove_existing_item_icon_variants

    all_i = _load_all_items()
    if item_id not in all_i:
        raise KeyError(f"Item '{item_id}' not found")
    ext = detect_image_ext(data, filename or "")
    icon_dir = item_icon_dir(item_id)
    icon_dir.mkdir(parents=True, exist_ok=True)
    remove_existing_item_icon_variants(item_id)
    dest = icon_dir / f"icon{ext}"
    with open(dest, "wb") as f:
        f.write(data)
    url = f"/api/library/items/{item_id}/icon"
    entry = all_i[item_id]
    entry["image"] = url
    all_i[item_id] = entry
    _save_all_items(all_i)
    return url


def find_item_icon_path(item_id: str) -> Optional[Path]:
    if not _is_safe_item_id(item_id):
        return None
    icon_dir = item_icon_dir(item_id)
    try:
        resolved_dir = icon_dir.resolve()
        resolved_base = ITEMS_MEDIA_DIR.resolve()
        if resolved_dir != resolved_base and resolved_base not in resolved_dir.parents:
            return None
    except OSError:
        return None
    if not icon_dir.is_dir():
        return None
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        p = icon_dir / f"icon{ext}"
        if p.is_file():
            try:
                if ITEMS_MEDIA_DIR.resolve() not in p.resolve().parents:
                    return None
            except OSError:
                return None
            return p
    return None


def _slugify_status_id(status_id: str) -> str:
    raw = str(status_id or "").strip().lower()
    slug = re.sub(r"\s+", "-", raw)
    slug = re.sub(r"[^a-z0-9_-]", "", slug)
    return slug[:64]


def status_icon_dir(status_id: str) -> Path:
    sid = _slugify_status_id(status_id)
    if not sid or not _is_safe_item_id(sid):
        raise ValueError(f"invalid status id: {status_id!r}")
    STATUS_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    return STATUS_MEDIA_DIR / sid


def save_status_icon(status_id: str, data: bytes, filename: str) -> str:
    """Write a status-effect icon; returns API URL path. Creates catalog entry if missing."""
    from engine.studio.media_manager import detect_image_ext, remove_existing_status_icon_variants

    sid = _slugify_status_id(status_id)
    if not sid:
        raise ValueError("status id is required")
    ext = detect_image_ext(data, filename or "")
    icon_dir = status_icon_dir(sid)
    remove_existing_status_icon_variants(sid)
    icon_dir.mkdir(parents=True, exist_ok=True)
    path = icon_dir / f"icon{ext}"
    path.write_bytes(data)
    url = f"/api/library/status/{sid}/icon"
    all_s = _load_all_status()
    entry = dict(all_s.get(sid) or {})
    entry.setdefault("id", sid)
    entry.setdefault("name", entry.get("name") or sid.replace("-", " ").replace("_", " ").title())
    entry["image"] = url
    all_s[sid] = entry
    _save_all_status(all_s)
    return url


def find_status_icon_path(status_id: str) -> Optional[Path]:
    sid = _slugify_status_id(status_id)
    if not sid or not _is_safe_item_id(sid):
        return None
    try:
        icon_dir = status_icon_dir(sid)
        resolved_dir = icon_dir.resolve()
        resolved_base = STATUS_MEDIA_DIR.resolve()
        if resolved_dir != resolved_base and resolved_base not in resolved_dir.parents:
            return None
    except (OSError, ValueError):
        return None
    if not icon_dir.is_dir():
        return None
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        p = icon_dir / f"icon{ext}"
        if p.is_file():
            try:
                if STATUS_MEDIA_DIR.resolve() not in p.resolve().parents:
                    return None
            except OSError:
                return None
            return p
    return None


def _load_all_status() -> dict:
    return _read_json(STATUS_FILE)


def _save_all_status(data: dict) -> None:
    _write_json(STATUS_FILE, data)


def _status_entry_with_image(sid: str, entry: dict) -> dict:
    out = dict(entry)
    out["id"] = sid
    if not out.get("image") and find_status_icon_path(sid):
        out["image"] = f"/api/library/status/{sid}/icon"
    return out


def list_status_effects() -> List[dict]:
    all_s = _load_all_status()
    out = []
    for sid, entry in all_s.items():
        if not isinstance(entry, dict):
            continue
        out.append(_status_entry_with_image(str(sid), entry))
    out.sort(key=lambda e: str(e.get("name") or e.get("id") or "").lower())
    return out


def get_status_effect(status_id: str) -> Optional[dict]:
    sid = _slugify_status_id(status_id)
    if not sid:
        return None
    all_s = _load_all_status()
    entry = all_s.get(sid)
    if entry is None or not isinstance(entry, dict):
        return None
    return _status_entry_with_image(sid, entry)


def create_status_effect(data: dict) -> dict:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Status effect name is required")
    sid = _slugify_status_id(data.get("id") or name)
    if not sid:
        raise ValueError("Status effect id is required")
    all_s = _load_all_status()
    base_id = sid
    counter = 2
    while sid in all_s:
        sid = f"{base_id}-{counter}"
        counter += 1
    from engine.status_mechanics import normalize_mechanics

    entry = {
        "id": sid,
        "name": name,
        "description": (data.get("description") or "").strip(),
        "tags": list(data.get("tags") or []),
        "mechanics": normalize_mechanics(data.get("mechanics")),
    }
    if data.get("image"):
        entry["image"] = str(data.get("image") or "").strip()
    icon_name = (data.get("icon_name") or "").strip()
    if icon_name:
        entry["icon_name"] = icon_name
    all_s[sid] = entry
    _save_all_status(all_s)
    status_icon_dir(sid).mkdir(parents=True, exist_ok=True)
    return _status_entry_with_image(sid, entry)


def update_status_effect(status_id: str, patch: dict) -> dict:
    sid = _slugify_status_id(status_id)
    all_s = _load_all_status()
    if sid not in all_s:
        raise KeyError(f"Status effect '{status_id}' not found")
    entry = dict(all_s[sid])
    for key in ("name", "description"):
        if key in patch:
            entry[key] = (patch[key] or "").strip() if isinstance(patch[key], str) else patch[key]
    if "tags" in patch:
        entry["tags"] = list(patch["tags"] or [])
    if "image" in patch and patch["image"] is not None:
        entry["image"] = str(patch["image"] or "").strip()
    if "icon_name" in patch:
        name_icon = (patch.get("icon_name") or "").strip()
        if name_icon:
            entry["icon_name"] = name_icon
        else:
            entry.pop("icon_name", None)
    if "mechanics" in patch:
        from engine.status_mechanics import normalize_mechanics

        entry["mechanics"] = normalize_mechanics(patch.get("mechanics"))
    entry["id"] = sid
    all_s[sid] = entry
    _save_all_status(all_s)
    return get_status_effect(sid) or entry


def delete_status_effect(status_id: str) -> dict:
    sid = _slugify_status_id(status_id)
    all_s = _load_all_status()
    if sid not in all_s:
        raise KeyError(f"Status effect '{status_id}' not found")
    try:
        icon_dir = status_icon_dir(sid)
        if icon_dir.is_dir():
            shutil.rmtree(icon_dir, ignore_errors=True)
    except ValueError:
        pass
    del all_s[sid]
    _save_all_status(all_s)
    return {"deleted": True, "id": sid}


def _load_all_tracks() -> dict:
    return _read_json(TRACKS_META_FILE)


def _save_all_tracks(data: dict) -> None:
    _write_json(TRACKS_META_FILE, data)


def list_tracks() -> List[dict]:
    all_t = _load_all_tracks()
    out = []
    for tid, t in all_t.items():
        entry = dict(t)
        entry["id"] = tid
        out.append(entry)
    return out


def get_track(track_id: str) -> Optional[dict]:
    all_t = _load_all_tracks()
    t = all_t.get(track_id)
    if t is None:
        return None
    entry = dict(t)
    entry["id"] = track_id
    return entry


def create_track(name: str, file_bytes: bytes, filename: str, tags: List[str]) -> dict:
    """Create a new track. Saves audio file and metadata entry."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Track name is required")
    if not file_bytes:
        raise ValueError("Audio file is required")

    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", filename).strip("._-")
    if not safe_name:
        safe_name = "track.mp3"
    ext = Path(safe_name).suffix.lower()
    if ext not in TRACK_AUDIO_EXT:
        raise ValueError(f"Unsupported audio format. Allowed: {', '.join(sorted(TRACK_AUDIO_EXT))}")

    tid = slugify_id(name)
    all_t = _load_all_tracks()
    base_id = tid
    counter = 2
    while tid in all_t:
        tid = f"{base_id}-{counter}"
        counter += 1

    dest = TRACKS_DIR / safe_name
    if dest.exists():
        stem = Path(safe_name).stem
        c = 2
        while dest.exists():
            safe_name = f"{stem}_{c}{ext}"
            dest = TRACKS_DIR / safe_name
            c += 1

    with open(dest, "wb") as f:
        f.write(file_bytes)

    entry = {
        "id": tid,
        "name": name,
        "file": safe_name,
        "tags": [t.strip().lower() for t in tags if t.strip()],
        "used_by": [],
    }
    all_t[tid] = entry
    _save_all_tracks(all_t)
    return entry


def update_track(track_id: str, patch: dict) -> dict:
    all_t = _load_all_tracks()
    if track_id not in all_t:
        raise KeyError(f"Track '{track_id}' not found")
    entry = all_t[track_id]
    if "name" in patch:
        entry["name"] = (patch["name"] or "").strip()
    if "tags" in patch:
        entry["tags"] = [t.strip().lower() for t in (patch["tags"] or []) if t.strip()]
    entry["id"] = track_id
    all_t[track_id] = entry
    _save_all_tracks(all_t)
    return entry


def delete_track(track_id: str, force: bool = False) -> dict:
    all_t = _load_all_tracks()
    if track_id not in all_t:
        raise KeyError(f"Track '{track_id}' not found")
    entry = all_t[track_id]
    used_by = list(entry.get("used_by") or [])
    if used_by and not force:
        return {
            "blocked": True,
            "used_by": used_by,
            "message": f"Used by {len(used_by)} world(s). Unlink first or force delete.",
        }
    if used_by:
        for ref in used_by:
            _remove_track_ref_from_world(ref, track_id)
    audio_file = entry.get("file")
    if audio_file:
        fp = TRACKS_DIR / audio_file
        if fp.is_file():
            try:
                fp.unlink()
            except OSError:
                pass
    del all_t[track_id]
    _save_all_tracks(all_t)
    return {"deleted": True, "id": track_id}


def link_track(track_id: str, world_id: Optional[str] = None) -> dict:
    all_t = _load_all_tracks()
    if track_id not in all_t:
        raise KeyError(f"Track '{track_id}' not found")
    entry = all_t[track_id]
    used_by = list(entry.get("used_by") or [])

    if world_id:
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("tracks") or [])
        if track_id not in refs:
            refs.append(track_id)
            cfg["tracks"] = refs
            _save_world_config(world_id, cfg)
        if world_id not in used_by:
            used_by.append(world_id)

    entry["used_by"] = used_by
    all_t[track_id] = entry
    _save_all_tracks(all_t)
    return entry


def unlink_track(track_id: str, world_id: Optional[str] = None) -> dict:
    all_t = _load_all_tracks()
    if track_id not in all_t:
        raise KeyError(f"Track '{track_id}' not found")
    entry = all_t[track_id]
    used_by = list(entry.get("used_by") or [])

    if world_id:
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("tracks") or [])
        if track_id in refs:
            refs.remove(track_id)
            cfg["tracks"] = refs
            _save_world_config(world_id, cfg)
        if world_id in used_by:
            used_by.remove(world_id)

    entry["used_by"] = used_by
    all_t[track_id] = entry
    _save_all_tracks(all_t)
    return entry


def _remove_track_ref_from_world(world_id: str, track_id: str) -> None:
    cfg = _load_world_config(world_id)
    refs = list(cfg.get("tracks") or [])
    if track_id in refs:
        refs.remove(track_id)
        cfg["tracks"] = refs
        _save_world_config(world_id, cfg)


def _normalize_import_entries(parsed: Any) -> Dict[str, Dict[str, Any]]:
    """Accept on-disk object maps or arrays of entries with id/name."""
    if isinstance(parsed, dict):
        out: Dict[str, Dict[str, Any]] = {}
        for key, val in parsed.items():
            kid = str(key).strip()
            if not kid or not isinstance(val, dict):
                continue
            out[kid] = dict(val)
        if out:
            return out
    if isinstance(parsed, list):
        out = {}
        for item in parsed:
            if not isinstance(item, dict):
                continue
            kid = str(item.get("id") or slugify_id(str(item.get("name") or ""))).strip()
            if kid:
                out[kid] = dict(item)
        if out:
            return out
    raise ValueError("Expected JSON object or array of entries")


def import_techniques_entries(parsed: Any, *, skip_existing: bool = True) -> Dict[str, Any]:
    entries = _normalize_import_entries(parsed)
    all_t = _load_all_techniques()
    imported: List[str] = []
    skipped: List[str] = []
    for kid, val in entries.items():
        if skip_existing and kid in all_t:
            skipped.append(kid)
            continue
        name = str(val.get("name") or kid).strip()
        if not name:
            skipped.append(kid)
            continue
        all_t[kid] = {
            "id": kid,
            "name": name,
            "description": str(val.get("description") or "").strip(),
            "cost": str(val.get("cost") or "").strip(),
            "requirements": str(val.get("requirements") or "").strip(),
            "tags": list(val.get("tags") or []),
            "used_by": list(val.get("used_by") or []),
        }
        imported.append(kid)
    if imported:
        _save_all_techniques(all_t)
    return {"imported": imported, "skipped": skipped, "count": len(imported)}


def import_items_entries(parsed: Any, *, skip_existing: bool = True) -> Dict[str, Any]:
    entries = _normalize_import_entries(parsed)
    all_i = _load_all_items()
    imported: List[str] = []
    skipped: List[str] = []
    for kid, val in entries.items():
        if skip_existing and kid in all_i:
            skipped.append(kid)
            continue
        name = str(val.get("name") or kid).strip()
        if not name:
            skipped.append(kid)
            continue
        attrs = val.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        all_i[kid] = {
            "id": kid,
            "name": name,
            "description": str(val.get("description") or "").strip(),
            "prompt_blurb": str(val.get("prompt_blurb") or "").strip(),
            "tags": list(val.get("tags") or []),
            "slot": str(val.get("slot") or "").strip(),
            "effects": str(val.get("effects") or "").strip(),
            "attributes": attrs,
            "stackable": bool(val.get("stackable", True)),
            "default_qty": max(1, int(val.get("default_qty") or 1)),
            "used_by": list(val.get("used_by") or []),
        }
        item_icon_dir(kid).mkdir(parents=True, exist_ok=True)
        imported.append(kid)
    if imported:
        _save_all_items(all_i)
    return {"imported": imported, "skipped": skipped, "count": len(imported)}


def import_status_entries(parsed: Any, *, skip_existing: bool = True) -> Dict[str, Any]:
    """Bulk-import status effects into library/status.json."""
    from engine.status_mechanics import normalize_mechanics

    entries = _normalize_import_entries(parsed)
    all_s = _load_all_status()
    imported: List[str] = []
    skipped: List[str] = []
    for kid, val in entries.items():
        sid = _slugify_status_id(val.get("id") or kid)
        if not sid:
            skipped.append(str(kid))
            continue
        if skip_existing and sid in all_s:
            skipped.append(sid)
            continue
        name = str(val.get("name") or sid).strip()
        if not name:
            skipped.append(sid)
            continue
        entry = {
            "id": sid,
            "name": name,
            "description": str(val.get("description") or "").strip(),
            "tags": list(val.get("tags") or []),
            "mechanics": normalize_mechanics(val.get("mechanics")),
        }
        if val.get("image"):
            entry["image"] = str(val.get("image") or "").strip()
        icon_name = str(val.get("icon_name") or "").strip()
        if icon_name:
            entry["icon_name"] = icon_name
        all_s[sid] = entry
        status_icon_dir(sid).mkdir(parents=True, exist_ok=True)
        imported.append(sid)
    if imported:
        _save_all_status(all_s)
    return {"imported": imported, "skipped": skipped, "count": len(imported)}


def import_tracks_metadata(parsed: Any, *, skip_existing: bool = True) -> Dict[str, Any]:
    """Import track metadata only; audio files must already exist under library/tracks/."""
    entries = _normalize_import_entries(parsed)
    all_t = _load_all_tracks()
    imported: List[str] = []
    skipped: List[str] = []
    missing_file: List[str] = []
    for kid, val in entries.items():
        if skip_existing and kid in all_t:
            skipped.append(kid)
            continue
        file_name = str(val.get("file") or "").strip()
        if not file_name or not (TRACKS_DIR / file_name).is_file():
            missing_file.append(kid)
            continue
        name = str(val.get("name") or kid).strip()
        if not name:
            skipped.append(kid)
            continue
        tags = val.get("tags") or []
        if isinstance(tags, list):
            tags = [str(t).strip().lower() for t in tags if str(t).strip()]
        else:
            tags = []
        all_t[kid] = {
            "id": kid,
            "name": name,
            "file": file_name,
            "tags": tags,
            "used_by": list(val.get("used_by") or []),
        }
        imported.append(kid)
    if imported:
        _save_all_tracks(all_t)
    return {
        "imported": imported,
        "skipped": skipped,
        "missing_file": missing_file,
        "count": len(imported),
    }


def import_library_characters(
    parsed: Any,
    *,
    skip_existing: bool = True,
    world_id: Optional[str] = None,
    link_to_world: bool = False,
) -> Dict[str, Any]:
    from engine import character_storage as cs

    entries = _normalize_import_entries(parsed)
    imported: List[str] = []
    skipped: List[str] = []
    linked: List[str] = []
    link_errors: List[Dict[str, str]] = []
    wid = (world_id or "").strip().lower() or None

    for kid, val in entries.items():
        if skip_existing and cs.load_library_character(kid):
            skipped.append(kid)
            continue
        cs.save_library_character(kid, val)
        imported.append(kid)

    if link_to_world and wid and wid != "standalone" and imported:
        from engine.studio.library_manager import link_character_to_world

        for kid in imported:
            try:
                out = link_character_to_world(wid, kid)
                if out.get("status") in ("linked", "already_linked"):
                    linked.append(kid)
            except Exception as exc:
                link_errors.append({"id": kid, "error": str(exc)})

    return {
        "imported": imported,
        "skipped": skipped,
        "linked": linked,
        "link_errors": link_errors,
        "count": len(imported),
    }


def bulk_link_techniques(world_id: str, technique_ids: List[str]) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    if not wid or wid == "standalone":
        raise ValueError("world_id required")
    all_t = _load_all_techniques()
    linked: List[str] = []
    missing: List[str] = []
    for raw in technique_ids or []:
        tid = str(raw or "").strip()
        if not tid:
            continue
        if tid not in all_t:
            missing.append(tid)
            continue
        link_technique(tid, world_id=wid)
        linked.append(tid)
    return {"linked": linked, "missing": missing, "count": len(linked)}


def bulk_link_items(world_id: str, item_ids: List[str]) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    if not wid or wid == "standalone":
        raise ValueError("world_id required")
    all_i = _load_all_items()
    linked: List[str] = []
    missing: List[str] = []
    for raw in item_ids or []:
        iid = str(raw or "").strip()
        if not iid:
            continue
        if iid not in all_i:
            missing.append(iid)
            continue
        link_item(iid, world_id=wid)
        linked.append(iid)
    return {"linked": linked, "missing": missing, "count": len(linked)}


def bulk_link_tracks(world_id: str, track_ids: List[str]) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    if not wid or wid == "standalone":
        raise ValueError("world_id required")
    all_t = _load_all_tracks()
    linked: List[str] = []
    missing: List[str] = []
    for raw in track_ids or []:
        tid = str(raw or "").strip()
        if not tid:
            continue
        if tid not in all_t:
            missing.append(tid)
            continue
        link_track(tid, world_id=wid)
        linked.append(tid)
    return {"linked": linked, "missing": missing, "count": len(linked)}


def bulk_link_characters(world_id: str, char_keys: List[str]) -> Dict[str, Any]:
    from engine.studio.library_manager import link_character_to_world
    from engine.studio.world_authoring import world_exists

    wid = (world_id or "").strip().lower()
    if not wid or wid == "standalone" or not world_exists(wid):
        raise ValueError("world_id required")
    linked: List[str] = []
    errors: List[Dict[str, str]] = []
    for raw in char_keys or []:
        key = str(raw or "").strip()
        if not key:
            continue
        try:
            out = link_character_to_world(wid, key)
            if out.get("status") in ("linked", "already_linked"):
                linked.append(key)
        except Exception as exc:
            errors.append({"id": key, "error": str(exc)})
    return {"linked": linked, "errors": errors, "count": len(linked)}


def run_library_migration() -> bool:
    """
    One-time migration: moves world-scoped techniques and tracks into the
    global library.  Returns True if migration ran, False if already done.
    """
    meta = _read_meta()
    if meta.get("library_migrated"):
        return False

    ensure_library()
    all_techniques = _load_all_techniques()
    all_tracks_meta = _load_all_tracks()

    if not WORLDS_DIR.is_dir():
        meta["library_migrated"] = True
        _write_meta(meta)
        return True

    for wdir in sorted(WORLDS_DIR.iterdir()):
        if not wdir.is_dir():
            continue
        world_id = wdir.name

        tech_path = wdir / "techniques.json"
        if tech_path.is_file():
            try:
                with open(tech_path, "r", encoding="utf-8") as f:
                    old_tech = json.load(f)
            except Exception:
                old_tech = {}

            if isinstance(old_tech, dict) and old_tech:
                technique_ids: List[str] = []
                for tech_name, tech_val in old_tech.items():
                    tid = slugify_id(tech_name)
                    base_id = tid
                    counter = 2
                    while tid in all_techniques:
                        # If it's the same technique from another world, just add used_by
                        existing = all_techniques[tid]
                        if existing.get("name", "").lower() == tech_name.lower():
                            break
                        tid = f"{base_id}-{counter}"
                        counter += 1

                    if tid in all_techniques:
                        # Already exists - just add used_by
                        ub = list(all_techniques[tid].get("used_by") or [])
                        if world_id not in ub:
                            ub.append(world_id)
                            all_techniques[tid]["used_by"] = ub
                    else:
                        desc = ""
                        cost = ""
                        requirements = ""
                        if isinstance(tech_val, str):
                            desc = tech_val
                        elif isinstance(tech_val, dict):
                            desc = (tech_val.get("description") or "").strip()
                            cost = (tech_val.get("cost") or "").strip()
                            requirements = (tech_val.get("requirements") or "").strip()

                        all_techniques[tid] = {
                            "id": tid,
                            "name": tech_name,
                            "description": desc,
                            "cost": cost,
                            "requirements": requirements,
                            "tags": [],
                            "used_by": [world_id],
                        }
                    technique_ids.append(tid)

                cfg = _load_world_config(world_id)
                cfg["techniques"] = technique_ids
                _save_world_config(world_id, cfg)

                bak = tech_path.with_suffix(".json.bak")
                try:
                    tech_path.rename(bak)
                except OSError:
                    pass

        chars_path = wdir / "characters.json"
        if chars_path.is_file():
            try:
                with open(chars_path, "r", encoding="utf-8") as f:
                    chars = json.load(f)
            except Exception:
                chars = {}
            if isinstance(chars, dict):
                changed = False
                for ckey, cdata in chars.items():
                    if not isinstance(cdata, dict):
                        continue
                    bt = cdata.get("base_techniques")
                    if isinstance(bt, list) and bt:
                        new_bt = []
                        for t_name in bt:
                            sid = slugify_id(str(t_name))
                            matched = None
                            for lib_id, lib_entry in all_techniques.items():
                                if lib_id == sid or lib_entry.get("name", "").lower() == str(t_name).lower():
                                    matched = lib_id
                                    break
                            new_bt.append(matched or sid)
                        if new_bt != bt:
                            cdata["base_techniques"] = new_bt
                            changed = True
                if changed:
                    _write_json(chars_path, chars)

        tracks_dir = wdir / "tracks"
        if tracks_dir.is_dir():
            old_meta_path = tracks_dir / "metadata.json"
            old_meta: dict = {}
            if old_meta_path.is_file():
                try:
                    with open(old_meta_path, "r", encoding="utf-8") as f:
                        old_meta = json.load(f)
                except Exception:
                    old_meta = {}

            track_ids: List[str] = []
            for fpath in sorted(tracks_dir.iterdir()):
                if not fpath.is_file():
                    continue
                if fpath.name.lower() == "metadata.json":
                    continue
                if fpath.suffix.lower() not in TRACK_AUDIO_EXT:
                    continue

                dest = TRACKS_DIR / fpath.name
                if not dest.exists():
                    try:
                        shutil.copy2(str(fpath), str(dest))
                    except OSError:
                        continue

                stem = fpath.stem
                tid = slugify_id(stem)
                base_id = tid
                counter = 2
                while tid in all_tracks_meta:
                    existing = all_tracks_meta[tid]
                    if existing.get("file") == fpath.name:
                        break
                    tid = f"{base_id}-{counter}"
                    counter += 1

                if tid in all_tracks_meta:
                    ub = list(all_tracks_meta[tid].get("used_by") or [])
                    if world_id not in ub:
                        ub.append(world_id)
                        all_tracks_meta[tid]["used_by"] = ub
                else:
                    tags = old_meta.get(fpath.name) or []
                    if isinstance(tags, list):
                        tags = [str(t).strip().lower() for t in tags if str(t).strip()]
                    else:
                        tags = []
                    all_tracks_meta[tid] = {
                        "id": tid,
                        "name": stem.replace("_", " ").replace("-", " ").title(),
                        "file": fpath.name,
                        "tags": tags,
                        "used_by": [world_id],
                    }
                track_ids.append(tid)

            if track_ids:
                cfg = _load_world_config(world_id)
                cfg["tracks"] = track_ids
                _save_world_config(world_id, cfg)

    _save_all_techniques(all_techniques)
    _save_all_tracks(all_tracks_meta)

    meta["library_migrated"] = True
    _write_meta(meta)
    print(f"[library] Migration complete: {len(all_techniques)} technique(s), {len(all_tracks_meta)} track(s)")
    return True
