"""
World-local catalog patches (techniques.json / items.json overrides).

When a world uses config.techniques / config.items ID lists, these files store
only fields that differ from the global library - not full catalog copies.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.authoring import WORLDS_DIR

_PATCH_SKIP = frozenset({"id", "used_by", "name"})


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def read_technique_patches(world_id: str) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    return _read_json(WORLDS_DIR / wid / "techniques.json")


def read_item_patches(world_id: str) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    return _read_json(WORLDS_DIR / wid / "items.json")


def write_technique_patches(world_id: str, patches: Dict[str, Any]) -> None:
    wid = (world_id or "").strip().lower()
    _write_json(WORLDS_DIR / wid / "techniques.json", patches if isinstance(patches, dict) else {})


def write_item_patches(world_id: str, patches: Dict[str, Any]) -> None:
    wid = (world_id or "").strip().lower()
    _write_json(WORLDS_DIR / wid / "items.json", patches if isinstance(patches, dict) else {})


def _normalize_patch_entries(parsed: Any) -> Dict[str, Dict[str, Any]]:
    if isinstance(parsed, dict):
        out: Dict[str, Dict[str, Any]] = {}
        for key, val in parsed.items():
            kid = str(key).strip()
            if not kid:
                continue
            if isinstance(val, str):
                out[kid] = {"description": val.strip()} if val.strip() else {}
            elif isinstance(val, dict):
                out[kid] = dict(val)
            else:
                out[kid] = {"description": str(val).strip()}
        return out
    if isinstance(parsed, list):
        out = {}
        for item in parsed:
            if not isinstance(item, dict):
                continue
            kid = str(item.get("id") or "").strip()
            if kid:
                out[kid] = dict(item)
        return out
    raise ValueError("Expected JSON object or array of patch entries")


def _strip_empty_patch(entry: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, val in (entry or {}).items():
        if key in _PATCH_SKIP:
            continue
        if val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        if isinstance(val, (list, dict)) and not val:
            continue
        out[key] = val
    return out


def merge_technique_patches(world_id: str, incoming: Any) -> Dict[str, Any]:
    """Merge patch entries into worlds/<id>/techniques.json. Empty patches remove the id."""
    entries = _normalize_patch_entries(incoming)
    current = read_technique_patches(world_id)
    imported: List[str] = []
    removed: List[str] = []
    for kid, patch in entries.items():
        cleaned = _strip_empty_patch(patch)
        if not cleaned:
            if kid in current:
                del current[kid]
                removed.append(kid)
            continue
        current[kid] = cleaned
        imported.append(kid)
    write_technique_patches(world_id, current)
    return {"merged": imported, "removed": removed, "count": len(current)}


def merge_item_patches(world_id: str, incoming: Any) -> Dict[str, Any]:
    entries = _normalize_patch_entries(incoming)
    current = read_item_patches(world_id)
    imported: List[str] = []
    removed: List[str] = []
    for kid, patch in entries.items():
        cleaned = _strip_empty_patch(patch)
        if not cleaned:
            if kid in current:
                del current[kid]
                removed.append(kid)
            continue
        current[kid] = cleaned
        imported.append(kid)
    write_item_patches(world_id, current)
    return {"merged": imported, "removed": removed, "count": len(current)}


def technique_levels_from_attrs(attrs: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Parse technique.<id>.level attribute keys into {technique_id: level}."""
    out: Dict[str, Any] = {}
    for key, val in (attrs or {}).items():
        k = str(key or "").strip()
        if not k.startswith("technique."):
            continue
        rest = k[len("technique.") :]
        if rest.endswith(".level"):
            tid = rest[: -len(".level")].strip()
            if tid:
                out[tid] = val
    return out


def technique_label_for_prompt(
    technique_id: str,
    catalog: Optional[Dict[str, Any]] = None,
) -> str:
    """Human-facing technique label for prompts (never expose raw kebab ids)."""
    tid = str(technique_id or "").strip()
    if not tid:
        return ""
    if isinstance(catalog, dict) and catalog:
        entry = catalog.get(tid)
        if not isinstance(entry, dict):
            needle = tid.lower()
            for key, val in catalog.items():
                if str(key).lower() == needle and isinstance(val, dict):
                    entry = val
                    break
                if isinstance(val, dict) and str(val.get("id") or "").lower() == needle:
                    entry = val
                    break
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            if name:
                return name
    return tid.replace("-", " ").replace("_", " ").strip().title() or tid


def format_technique_id_list(
    technique_ids: List[str],
    attrs: Optional[Dict[str, Any]] = None,
    *,
    catalog: Optional[Dict[str, Any]] = None,
) -> str:
    """Render technique ids as display names with optional SQLite progression levels."""
    levels = technique_levels_from_attrs(attrs)
    parts: List[str] = []
    for raw in technique_ids or []:
        tid = str(raw or "").strip()
        if not tid:
            continue
        label = technique_label_for_prompt(tid, catalog)
        lvl = levels.get(tid)
        if lvl is not None and str(lvl).strip() != "":
            parts.append(f"{label} (Lv {lvl})")
        else:
            parts.append(label)
    return ", ".join(parts) if parts else "none"


def world_ids_from_used_by(used_by: List[str]) -> List[str]:
    """Collect world slugs referenced in library used_by lists."""
    worlds: set[str] = set()
    for ref in used_by or []:
        s = str(ref or "").strip().lower()
        if not s:
            continue
        if ":" in s:
            worlds.add(s.split(":", 1)[0])
        else:
            worlds.add(s)
    return sorted(worlds)
