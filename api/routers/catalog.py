from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from api.validators import default_world_slug as _default_world_slug
from api.validators import validate_world_slug as _validate_world_slug
from engine import authoring as world_authoring
from engine.paths import data_root
from engine.state_manager import StateManager, close_state_manager

_PROJECT_ROOT = data_root()

router = APIRouter(tags=["catalog"])

@router.get("/worlds")
def list_worlds():
    """World folders that have a config.json (playable or authorable)."""
    entries = world_authoring.list_world_entries()
    return {
        "worlds": [row["id"] for row in entries],
        "entries": entries,
    }

@router.get("/home/catalog")
def home_catalog():
    """Worlds, personas, and resume snapshot for the Home / Library UI."""
    try:
        from engine.home_catalog import build_home_catalog

        return build_home_catalog()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

def _lore_key_display_title(key: str) -> str:
    """world.json keys are snake_case; expose readable Title Case in the encyclopedia."""
    base = str(key).replace("_", " ").strip()
    return base.title() if base else str(key)

def _lore_preview(body: str) -> str:
    text = str(body or "").strip()
    return text if len(text) <= 400 else text[:397] + "…"


def _lorebook_title(entry: dict, fallback: str) -> str:
    title = str(entry.get("comment") or entry.get("name") or "").strip()
    if title:
        return title
    keys = entry.get("keys") if entry.get("keys") is not None else entry.get("key")
    if isinstance(keys, str):
        keys = [keys]
    if isinstance(keys, list):
        for key in keys:
            text = str(key or "").strip()
            if text:
                return text
    return fallback


def _append_imported_lorebook_entries(entries: list, world: str) -> None:
    """Card lorebooks and Obsidian notes compiled under worlds/<id>/lorebooks."""
    lb_dir = Path(_PROJECT_ROOT) / "worlds" / world / "lorebooks"
    if not lb_dir.is_dir():
        return
    for path in sorted(lb_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        for index, raw in enumerate(data.get("entries") or []):
            if not isinstance(raw, dict) or not raw.get("enabled", True):
                continue
            body = str(raw.get("content") or "").strip()
            if not body:
                continue
            title = _lorebook_title(raw, path.stem)
            entry_id = str(raw.get("id") or f"{path.stem}:{index}").strip()
            entries.append(
                {
                    "id": f"lorebook:{path.stem}:{entry_id}",
                    "title": title,
                    "category": "Imported",
                    "body": body,
                    "preview": _lore_preview(body),
                }
            )


_LORE_CATEGORY = {
    "physics": "Lore",
    "soul": "Religion & Soul",
    "vows": "Religion & Vows",
    "advanced_operations": "History & Ops",
    "barriers": "Locations & Barriers",
    "phenomena": "History & Phenomena",
    "locations": "Locations",
}

@router.get("/world_lore")
def get_world_lore(world: str = ""):
    """Browsable encyclopedia entries from worlds/<world>/world.json (string fields)."""
    world = _validate_world_slug(world.strip() or _default_world_slug())
    path = os.path.join(str(_PROJECT_ROOT), "worlds", world, "world.json")
    if not os.path.isfile(path):
        return {"entries": [], "world": world}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"entries": [], "world": world, "error": "unreadable"}
    if not isinstance(data, dict):
        return {"entries": [], "world": world}
    entries = []
    for key, val in data.items():
        if not isinstance(val, str):
            continue
        title = _lore_key_display_title(key)
        cat = _LORE_CATEGORY.get(str(key), "Lore")
        body = val.strip()
        preview = body if len(body) <= 400 else body[:397] + "…"
        entries.append(
            {
                "id": str(key),
                "title": title,
                "category": cat,
                "body": body,
                "preview": preview,
            }
        )
    _append_imported_lorebook_entries(entries, world)
    chars_path = os.path.join(
        str(_PROJECT_ROOT), "worlds", world, "characters.json"
    )
    lib_path = os.path.join(str(_PROJECT_ROOT), "library", "characters.json")
    library = {}
    if os.path.isfile(lib_path):
        try:
            with open(lib_path, "r", encoding="utf-8") as lf:
                library = json.load(lf)
        except: pass

    if os.path.isfile(chars_path):
        try:
            with open(chars_path, "r", encoding="utf-8") as cf:
                roster = json.load(cf)
        except Exception:
            roster = {}
        if isinstance(roster, dict):
            for key, cdata in roster.items():
                if not isinstance(cdata, dict):
                    continue

                lib_data = library.get(key, {})
                full_data = {**lib_data, **cdata}
                
                display = (full_data.get("name") or str(key) or "?").strip()
                bits = []
                for field in ("bio", "description", "appearance", "personality", "speech_style", "combat_behavior"):
                    val = full_data.get(field)
                    if isinstance(val, str) and val.strip():
                        label = str(field).replace("_", " ").title()
                        bits.append(f"{label}: {val.strip()}")
                
                body = "\n\n".join(bits) if bits else "No written bio fields on this character."
                preview = body if len(body) <= 400 else body[:397] + "…"
                entries.append(
                    {
                        "id": f"person:{key}",
                        "title": display,
                        "category": "People",
                        "body": body,
                        "preview": preview,
                    }
                )
    entries.sort(key=lambda e: (e["category"], e["title"].lower()))
    return {"entries": entries, "world": world}

@router.get("/world_config")
def get_world_config(world: str = ""):
    """Returns the world's config.json for frontend UI configuration."""
    world = _validate_world_slug(world.strip() or _default_world_slug())
    config_path = os.path.join(str(_PROJECT_ROOT), "worlds", world, "config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[API] Error loading world config: {e}")
            return {}
    return {}

@router.get("/roster")
def get_roster(world: str = ""):
    """Dynamically fetches the available characters from the requested world's JSON."""
    world = _validate_world_slug(world.strip() or _default_world_slug())
    state = StateManager(world_name=world, enable_retriever=False)
    try:
        roster_names = []
        for cid, char_data in state.characters.items():
            if not isinstance(char_data, dict):
                continue
            nm = str(char_data.get("name") or cid or "").strip()
            if nm:
                roster_names.append(nm)

        out: Dict[str, Any] = {"roster": roster_names}
        if not roster_names:
            out["warning"] = f"No characters found for world '{world}'"
        return out
    finally:
        close_state_manager(state)

@router.get("/tracks")
def get_tracks(world: str = ""):
    """Fetches a list of available music tracks for the requested world."""
    world = _validate_world_slug(world.strip() or _default_world_slug())
    tracks_dir = os.path.join(str(_PROJECT_ROOT), "worlds", world, "tracks")
    if not os.path.exists(tracks_dir):
        return {"tracks": []}
    
    valid_extensions = {".mp3", ".wav", ".ogg", ".flac"}
    tracks = []
    for f in os.listdir(tracks_dir):
        if os.path.isfile(os.path.join(tracks_dir, f)):
            if any(f.lower().endswith(ext) for ext in valid_extensions):
                tracks.append(f)
    return {"tracks": tracks}

@router.get("/music_metadata")
def get_music_metadata(world: str = ""):
    """Fetches the metadata mapping for music tracks."""
    world = _validate_world_slug(world.strip() or _default_world_slug())
    meta_path = os.path.join(str(_PROJECT_ROOT), "worlds", world, "tracks", "metadata.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[API] Error loading music metadata: {e}")
            return {}
    return {}

@router.get("/worlds/{world_id}/tracks/{filename}")
def serve_world_track(world_id: str, filename: str):
    """Stream BGM from `worlds/<world_id>/tracks/` (same host as the API; avoid a separate :8080 server)."""
    import re
    from pathlib import Path

    wid = (world_id or "").strip().lower()
    if not wid or not re.match(r"^[a-z0-9][a-z0-9_-]{0,127}$", wid, re.I):
        raise HTTPException(status_code=400, detail="Invalid world id")
    safe = Path(filename or "").name
    if not re.match(r"^[\w.\-()]+\.(mp3|wav|ogg|flac)$", safe, re.I):
        raise HTTPException(status_code=400, detail="Invalid track file")
    root = _PROJECT_ROOT / "worlds" / wid / "tracks"
    try:
        dest = (root / safe).resolve()
        root_r = root.resolve()
        if not str(dest).startswith(str(root_r)) or not dest.is_file():
            raise HTTPException(status_code=404, detail="Track not found")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Track not found")
    ext = dest.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }.get(ext, "application/octet-stream")
    return FileResponse(str(dest), media_type=media, filename=safe)

@router.get("/library/tracks/file/{filename}")
def serve_library_track_file(filename: str):
    """Stream BGM from the global ``library/tracks`` pool (any world / session may use these)."""
    import re
    from pathlib import Path

    from engine.library_ops import TRACKS_DIR

    safe = Path(filename or "").name
    if not re.match(r"^[\w.\-()]+\.(mp3|wav|ogg|flac)$", safe, re.I):
        raise HTTPException(status_code=400, detail="Invalid track file")
    try:
        root = TRACKS_DIR.resolve()
        dest = (TRACKS_DIR / safe).resolve()
        if not str(dest).startswith(str(root)) or not dest.is_file():
            raise HTTPException(status_code=404, detail="Track not found")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Track not found")
    ext = dest.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }.get(ext, "application/octet-stream")
    return FileResponse(str(dest), media_type=media, filename=safe)

