"""Bulk library import, linking, and one-time migration."""

from __future__ import annotations

import json
import shutil
from typing import Any, Dict, List, Optional

from engine import library_io as lib_io
from engine.library_io import (
    TRACK_AUDIO_EXT,
    _load_world_config,
    _read_json,
    _read_meta,
    _save_world_config,
    _write_json,
    _write_meta,
    ensure_library,
    slugify_id,
)
from engine.library_items import (
    _load_all_items,
    _save_all_items,
    item_icon_dir,
    link_item,
)
from engine.library_status import (
    _load_all_status,
    _save_all_status,
    _slugify_status_id,
    status_icon_dir,
)
from engine.library_techniques import (
    _load_all_techniques,
    _save_all_techniques,
    link_technique,
)
from engine.library_tracks import (
    _load_all_tracks,
    _save_all_tracks,
    link_track,
)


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
    rejected: List[str] = []
    for kid, val in entries.items():
        if skip_existing and kid in all_t:
            skipped.append(kid)
            continue
        file_name = str(val.get("file") or "").strip()
        if not file_name:
            missing_file.append(kid)
            continue
        try:
            dest = lib_io.contained_track_path(file_name)
        except ValueError:
            rejected.append(kid)
            continue
        if not dest.is_file():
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
        "rejected": rejected,
        "count": len(imported),
    }


def import_library_characters(
    parsed: Any,
    *,
    skip_existing: bool = True,
    world_id: Optional[str] = None,
    link_to_world: bool = False,
) -> Dict[str, Any]:
    from fastapi import HTTPException

    from api.validators import validate_char_id
    from engine import character_storage as cs

    entries = _normalize_import_entries(parsed)
    imported: List[str] = []
    skipped: List[str] = []
    rejected: List[str] = []
    linked: List[str] = []
    link_errors: List[Dict[str, str]] = []
    wid = (world_id or "").strip().lower() or None

    for kid, val in entries.items():
        try:
            cid = validate_char_id(kid)
        except HTTPException:
            rejected.append(kid)
            continue
        if skip_existing and cs.load_library_character(cid):
            skipped.append(cid)
            continue
        cs.save_library_character(cid, val)
        imported.append(cid)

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
        "rejected": rejected,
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

    if not lib_io.WORLDS_DIR.is_dir():
        meta["library_migrated"] = True
        _write_meta(meta)
        return True

    for wdir in sorted(lib_io.WORLDS_DIR.iterdir()):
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

                dest = lib_io.TRACKS_DIR / fpath.name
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


def repair_demo_techniques() -> List[str]:
    """Give the showcase world back the techniques a 0.9 first launch dropped.

    That launch ran ``run_library_migration`` on a world already in the current
    layout, which left its technique list with one stray copy and a ``.bak``
    file. Runs once. Adds only ids the shipped characters know, keeps every
    entry already listed, and never writes over an edited library technique.
    """
    from engine.paths import _SEED_WORLDS, resource_root

    meta = _read_meta()
    if meta.get("demo_techniques_repaired"):
        return []
    shipped = _read_json(resource_root() / "library" / "techniques.json")
    library = _load_all_techniques()
    restored: List[str] = []
    damaged = False
    for world_id in _SEED_WORLDS:
        if not (lib_io.WORLDS_DIR / world_id / "techniques.json.bak").is_file():
            continue
        damaged = True
        known: List[str] = []
        for path in sorted((resource_root() / "worlds" / world_id / "characters").glob("*.json")):
            card = _read_json(resource_root() / "library" / "characters" / path.name)
            known.extend(str(tid) for tid in card.get("base_techniques") or [])
        cfg = _load_world_config(world_id)
        listed = list(cfg.get("techniques") or [])
        missing = [t for t in dict.fromkeys(known) if t in library and t not in listed]
        if missing:
            cfg["techniques"] = missing + listed
            _save_world_config(world_id, cfg)
            restored.extend(missing)
    if not damaged:
        return []
    # 0.9 shipped these without a severity. Fill it in where nothing else changed.
    for tid, entry in shipped.items():
        new_mech = entry.get("mechanics") or {}
        old_mech = {k: v for k, v in new_mech.items() if k != "impact_severity"}
        if library.get(tid) == {**entry, "mechanics": old_mech}:
            library[tid] = entry
    _save_all_techniques(library)
    meta["demo_techniques_repaired"] = True
    _write_meta(meta)
    if restored:
        print(f"[library] Restored demo technique(s): {', '.join(restored)}")
    return restored
