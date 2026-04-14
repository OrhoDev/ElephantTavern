"""
Global Library operations for ElephanTavern.

Techniques and tracks are first-class library entities stored under ``library/``.
Worlds and characters hold *reference lists* — arrays of IDs pointing into the
library.  Link / unlink helpers keep ``used_by`` in sync.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).parent.parent
LIBRARY_DIR = ROOT_DIR / "library"
TECHNIQUES_FILE = LIBRARY_DIR / "techniques.json"
TRACKS_DIR = LIBRARY_DIR / "tracks"
TRACKS_META_FILE = TRACKS_DIR / "metadata.json"
ITEMS_FILE = LIBRARY_DIR / "items.json"
META_FILE = ROOT_DIR / "elephantavern.json"

try:
    from engine.authoring import WORLDS_DIR
except ImportError:
    WORLDS_DIR = ROOT_DIR / "worlds"

TRACK_AUDIO_EXT = {".mp3", ".wav", ".ogg", ".flac"}


# ── helpers ────────────────────────────────────────────────────────────────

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


# ── scaffold ───────────────────────────────────────────────────────────────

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


# ── world / character config helpers ───────────────────────────────────────

def _load_world_config(world_id: str) -> dict:
    p = WORLDS_DIR / world_id / "config.json"
    return _read_json(p)


def _save_world_config(world_id: str, cfg: dict) -> None:
    p = WORLDS_DIR / world_id / "config.json"
    _write_json(p, cfg)


def _load_characters_file(world_id: str) -> dict:
    p = WORLDS_DIR / world_id / "characters.json"
    return _read_json(p)


def _save_characters_file(world_id: str, data: dict) -> None:
    p = WORLDS_DIR / world_id / "characters.json"
    _write_json(p, data)


# ═══════════════════════════════════════════════════════════════════════════
# TECHNIQUES
# ═══════════════════════════════════════════════════════════════════════════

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
        out.append(entry)
    return out


def get_technique(technique_id: str) -> Optional[dict]:
    all_t = _load_all_techniques()
    t = all_t.get(technique_id)
    if t is None:
        return None
    entry = dict(t)
    entry["id"] = technique_id
    return entry


def create_technique(data: dict) -> dict:
    """Create a new technique in the global library. Returns the created entry."""
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Technique name is required")
    tid = data.get("id") or slugify_id(name)
    all_t = _load_all_techniques()
    # Ensure unique ID
    base_id = tid
    counter = 2
    while tid in all_t:
        tid = f"{base_id}-{counter}"
        counter += 1
    entry = {
        "id": tid,
        "name": name,
        "description": (data.get("description") or "").strip(),
        "cost": (data.get("cost") or "").strip(),
        "requirements": (data.get("requirements") or "").strip(),
        "tags": list(data.get("tags") or []),
        "used_by": list(data.get("used_by") or []),
    }
    all_t[tid] = entry
    _save_all_techniques(all_t)
    return entry


def update_technique(technique_id: str, patch: dict) -> dict:
    """Partial update of an existing technique."""
    all_t = _load_all_techniques()
    if technique_id not in all_t:
        raise KeyError(f"Technique '{technique_id}' not found")
    entry = all_t[technique_id]
    for key in ("name", "description", "cost", "requirements"):
        if key in patch:
            entry[key] = (patch[key] or "").strip() if isinstance(patch[key], str) else patch[key]
    if "tags" in patch:
        entry["tags"] = list(patch["tags"] or [])
    entry["id"] = technique_id
    all_t[technique_id] = entry
    _save_all_techniques(all_t)
    return entry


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
    # Force delete — clean up all references
    if used_by:
        for ref in used_by:
            _remove_technique_ref_from_world(ref, technique_id)
        _remove_technique_ref_from_all_characters(technique_id)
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
        # Add to world config
        cfg = _load_world_config(world_id)
        refs = list(cfg.get("techniques") or [])
        if technique_id not in refs:
            refs.append(technique_id)
            cfg["techniques"] = refs
            _save_world_config(world_id, cfg)
        if world_id not in used_by:
            used_by.append(world_id)

    if char_id and char_world:
        # Add to character's base_techniques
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
        # Check if world still uses this technique at all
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


# ═══════════════════════════════════════════════════════════════════════════
# TRACKS
# ═══════════════════════════════════════════════════════════════════════════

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

    # Sanitize filename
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

    # Ensure unique filename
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
    # Remove references
    if used_by:
        for ref in used_by:
            _remove_track_ref_from_world(ref, track_id)
    # Delete audio file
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


# ═══════════════════════════════════════════════════════════════════════════
# MIGRATION
# ═══════════════════════════════════════════════════════════════════════════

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

        # ── migrate techniques ──────────────────────────────────────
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
                    # Deduplicate ID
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
                        # Already exists — just add used_by
                        ub = list(all_techniques[tid].get("used_by") or [])
                        if world_id not in ub:
                            ub.append(world_id)
                            all_techniques[tid]["used_by"] = ub
                    else:
                        # Create new entry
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

                # Write reference list into config
                cfg = _load_world_config(world_id)
                cfg["techniques"] = technique_ids
                _save_world_config(world_id, cfg)

                # Backup old file
                bak = tech_path.with_suffix(".json.bak")
                try:
                    tech_path.rename(bak)
                except OSError:
                    pass

        # ── migrate character base_techniques to IDs ────────────────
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
                            # Find matching library ID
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

        # ── migrate tracks ──────────────────────────────────────────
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

                # Copy file to library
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
