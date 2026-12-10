"""Library filesystem constants and JSON helpers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from engine.paths import data_root
from engine.authoring import WORLDS_DIR, contained_world_dir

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
BARS_FILE = LIBRARY_DIR / "bars.json"
META_FILE = ROOT_DIR / "elephantavern.json"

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
    from engine.atomic_io import write_json_atomic

    write_json_atomic(path, data)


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
    if not BARS_FILE.is_file():
        _write_json(BARS_FILE, {})
    ITEMS_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    TECHNIQUES_MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def _world_config_path(world_id: str) -> Path:
    """``worlds/<slug>/config.json``, or ValueError when ``world_id`` escapes."""
    return contained_world_dir(world_id, WORLDS_DIR) / "config.json"


def contained_track_path(file_name: str) -> Path:
    """Resolve a track file name and require it to stay inside ``TRACKS_DIR``.

    Does not require the file to exist. Absolute paths and ``..`` segments raise
    ValueError so import and delete cannot touch a sibling such as ``techniques.json``.
    """
    name = str(file_name or "").strip()
    if not name:
        raise ValueError("track file name required")
    candidate = Path(name)
    if candidate.is_absolute() or candidate.drive:
        raise ValueError(f"track file escapes tracks directory: {file_name!r}")
    root = TRACKS_DIR.resolve()
    try:
        dest = (TRACKS_DIR / name).resolve()
    except (OSError, ValueError) as exc:
        raise ValueError(f"track file escapes tracks directory: {file_name!r}") from exc
    if root not in dest.parents:
        raise ValueError(f"track file escapes tracks directory: {file_name!r}")
    return dest


def _load_world_config(world_id: str) -> dict:
    return _read_json(_world_config_path(world_id))


def _save_world_config(world_id: str, cfg: dict) -> None:
    _write_json(_world_config_path(world_id), cfg)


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
