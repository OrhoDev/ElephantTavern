"""
Resolve global library entries with per-world overrides (techniques, items).

Worlds using config ID lists merge ``library/*.json`` with ``worlds/<id>/*.json``
overrides. Legacy worlds without ID lists keep using the world file as the full catalog.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.paths import data_root

ROOT_DIR = data_root()
LIBRARY_DIR = ROOT_DIR / "library"
TECHNIQUES_FILE = LIBRARY_DIR / "techniques.json"
ITEMS_FILE = LIBRARY_DIR / "items.json"
STATUS_FILE = LIBRARY_DIR / "status.json"

from engine.authoring import WORLDS_DIR

_SKIP_MERGE_KEYS = frozenset({"id", "used_by"})


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_world_config(world_id: str) -> dict:
    return _read_json(WORLDS_DIR / world_id / "config.json")


def merge_catalog_entry(
    global_entry: Optional[Any],
    override: Optional[Any],
) -> Optional[Dict[str, Any]]:
    """Merge a library record with world-local override fields (override wins when set)."""
    if global_entry is None and override is None:
        return None
    if global_entry is None:
        return dict(override) if isinstance(override, dict) else {"description": str(override)}
    if override is None:
        return dict(global_entry) if isinstance(global_entry, dict) else {"description": str(global_entry)}

    base = dict(global_entry) if isinstance(global_entry, dict) else {"description": str(global_entry)}
    if isinstance(override, str):
        base["description"] = override.strip() or base.get("description", "")
        return base
    if not isinstance(override, dict):
        return base

    for key, val in override.items():
        if key in _SKIP_MERGE_KEYS:
            continue
        if val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        if isinstance(val, (list, dict)) and not val:
            continue
        base[key] = val
    gid = global_entry.get("id") if isinstance(global_entry, dict) else None
    if gid and "id" not in base:
        base["id"] = gid
    return base


def resolve_techniques_catalog(world_id: str) -> Dict[str, Dict[str, Any]]:
    """
    Return technique id -> merged entry dict for a world.
    Legacy mode (no config.techniques list): world ``techniques.json`` only.
    """
    wdir = WORLDS_DIR / world_id
    config = _load_world_config(world_id)
    world_file = _read_json(wdir / "techniques.json")
    technique_ids = config.get("techniques")

    if isinstance(technique_ids, list):
        library = _read_json(TECHNIQUES_FILE)
        resolved: Dict[str, Dict[str, Any]] = {}
        for tid in technique_ids:
            tid = str(tid).strip()
            if not tid:
                continue
            merged = merge_catalog_entry(library.get(tid), world_file.get(tid))
            if merged is None:
                continue
            merged.setdefault("id", tid)
            merged.setdefault("name", merged.get("name") or tid)
            resolved[tid] = merged
        return resolved

    # Legacy: entire world file is authoritative
    out: Dict[str, Dict[str, Any]] = {}
    for key, val in world_file.items():
        if isinstance(val, dict):
            entry = dict(val)
            entry.setdefault("id", key)
            entry.setdefault("name", entry.get("name") or key)
            out[key] = entry
        else:
            out[key] = {"id": key, "name": key, "description": str(val)}
    return out


def resolve_items_catalog(world_id: str) -> Dict[str, Dict[str, Any]]:
    """Return item id -> merged entry dict for a world."""
    wdir = WORLDS_DIR / world_id
    config = _load_world_config(world_id)
    world_file = _read_json(wdir / "items.json")
    item_ids = config.get("items")

    if isinstance(item_ids, list):
        library = _read_json(ITEMS_FILE)
        resolved: Dict[str, Dict[str, Any]] = {}
        for iid in item_ids:
            iid = str(iid).strip()
            if not iid:
                continue
            merged = merge_catalog_entry(library.get(iid), world_file.get(iid))
            if merged is None:
                continue
            merged.setdefault("id", iid)
            merged.setdefault("name", merged.get("name") or iid)
            resolved[iid] = merged
        return resolved

    out: Dict[str, Dict[str, Any]] = {}
    for key, val in world_file.items():
        if isinstance(val, dict):
            entry = dict(val)
            entry.setdefault("id", key)
            entry.setdefault("name", entry.get("name") or key)
            out[key] = entry
        else:
            out[key] = {"id": key, "name": key, "description": str(val)}
    return out


def resolve_status_catalog(world_id: str) -> Dict[str, Dict[str, Any]]:
    """Return status id -> entry dict.

    Statuses are a global library; worlds do not currently keep an allow-list.
    ``world_id`` is accepted so callers match the techniques/items resolve shape.
    """
    _ = world_id
    library = _read_json(STATUS_FILE)
    out: Dict[str, Dict[str, Any]] = {}
    for key, val in library.items():
        if isinstance(val, dict):
            entry = dict(val)
            entry.setdefault("id", key)
            entry.setdefault("name", entry.get("name") or key)
            out[key] = entry
        else:
            out[key] = {"id": key, "name": key, "description": str(val)}
    return out


def catalog_icon_url(kind: str, entry_id: str) -> str:
    return f"/api/library/{kind}/{entry_id}/icon"
