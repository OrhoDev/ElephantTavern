"""Global library technique CRUD and linking."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import library_io as lib_io
from engine.library_io import (
    _is_safe_item_id,
    _load_characters_file,
    _load_world_config,
    _read_json,
    _save_characters_file,
    _save_world_config,
    _write_json,
    slugify_id,
)


def _load_all_techniques() -> dict:
    return _read_json(lib_io.TECHNIQUES_FILE)


def _save_all_techniques(data: dict) -> None:
    _write_json(lib_io.TECHNIQUES_FILE, data)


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
    lib_io.TECHNIQUES_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    return lib_io.TECHNIQUES_MEDIA_DIR / technique_id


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
        resolved_base = lib_io.TECHNIQUES_MEDIA_DIR.resolve()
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
                if lib_io.TECHNIQUES_MEDIA_DIR.resolve() not in p.resolve().parents:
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
    if not lib_io.WORLDS_DIR.is_dir():
        return
    for wdir in lib_io.WORLDS_DIR.iterdir():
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
