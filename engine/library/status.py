"""Global library status-effect CRUD and icons."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import List, Optional

from engine import library_io as lib_io
from engine.library_io import (
    _is_safe_item_id,
    _read_json,
    _write_json,
)
from engine.name_ids import fingerprint, plain_id


def _slugify_status_id(status_id: str) -> str:
    raw = str(status_id or "").strip().lower()
    if fingerprint(raw):
        return plain_id(raw, sep="-", word="status")
    slug = re.sub(r"\s+", "-", raw)
    slug = re.sub(r"[^a-z0-9_-]", "", slug)
    return slug[:64]


def status_icon_dir(status_id: str) -> Path:
    sid = _slugify_status_id(status_id)
    if not sid or not _is_safe_item_id(sid):
        raise ValueError(f"invalid status id: {status_id!r}")
    lib_io.STATUS_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    return lib_io.STATUS_MEDIA_DIR / sid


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
        resolved_base = lib_io.STATUS_MEDIA_DIR.resolve()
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
                if lib_io.STATUS_MEDIA_DIR.resolve() not in p.resolve().parents:
                    return None
            except OSError:
                return None
            return p
    return None


def _load_all_status() -> dict:
    return _read_json(lib_io.STATUS_FILE)


def _save_all_status(data: dict) -> None:
    _write_json(lib_io.STATUS_FILE, data)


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
