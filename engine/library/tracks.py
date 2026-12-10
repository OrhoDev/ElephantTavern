"""Global library audio track CRUD and linking."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from engine import library_io as lib_io
from engine.music_mood_tags import normalize_track_mood_tags
from engine.library_io import (
    TRACK_AUDIO_EXT,
    _load_world_config,
    _read_json,
    _save_world_config,
    _write_json,
    slugify_id,
)


def _load_all_tracks() -> dict:
    return _read_json(lib_io.TRACKS_META_FILE)


def _save_all_tracks(data: dict) -> None:
    _write_json(lib_io.TRACKS_META_FILE, data)


def list_tracks() -> List[dict]:
    all_t = _load_all_tracks()
    out = []
    for tid, t in all_t.items():
        entry = dict(t)
        entry["id"] = tid
        if "tags" in entry:
            entry["tags"] = normalize_track_mood_tags(entry.get("tags"))
        out.append(entry)
    return out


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

    dest = lib_io.TRACKS_DIR / safe_name
    if dest.exists():
        stem = Path(safe_name).stem
        c = 2
        while dest.exists():
            safe_name = f"{stem}_{c}{ext}"
            dest = lib_io.TRACKS_DIR / safe_name
            c += 1

    with open(dest, "wb") as f:
        f.write(file_bytes)

    entry = {
        "id": tid,
        "name": name,
        "file": safe_name,
        "tags": normalize_track_mood_tags(tags),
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
        entry["tags"] = normalize_track_mood_tags(patch.get("tags"))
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
    audio_file = entry.get("file")
    audio_path = None
    if audio_file:
        # Reject escapes before unlinking or rewriting world configs.
        audio_path = lib_io.contained_track_path(str(audio_file))
    if used_by:
        for ref in used_by:
            _remove_track_ref_from_world(ref, track_id)
    if audio_path is not None and audio_path.is_file():
        try:
            audio_path.unlink()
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
