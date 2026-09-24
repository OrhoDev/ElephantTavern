"""Global library item CRUD and linking."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import List, Optional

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


def _load_all_items() -> dict:
    return _read_json(lib_io.ITEMS_FILE)


def _save_all_items(data: dict) -> None:
    _write_json(lib_io.ITEMS_FILE, data)


def item_icon_dir(item_id: str) -> Path:
    if not _is_safe_item_id(item_id):
        raise ValueError(f"invalid item id: {item_id!r}")
    return lib_io.ITEMS_MEDIA_DIR / item_id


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
        resolved_base = lib_io.ITEMS_MEDIA_DIR.resolve()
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
                if lib_io.ITEMS_MEDIA_DIR.resolve() not in p.resolve().parents:
                    return None
            except OSError:
                return None
            return p
    return None
