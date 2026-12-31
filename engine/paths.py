"""
Project / data path resolution for dev and packaged desktop builds.

Dev: repo root is both resource and data root.
Frozen (PyInstaller): resources live in ``sys._MEIPASS``; writable data lives in
AppData / Application Support so upgrades do not wipe saves.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "ElephantTavern"

# Public installer seeds only the showcase demo (not personal/WIP worlds).
_SEED_WORLDS = ("ashfall_crossing",)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def resource_root() -> Path:
    """Read-only bundle / repo root (code, frontend/dist, seed content)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def data_root() -> Path:
    """Writable root for worlds, library, saves, and .env."""
    override = (os.environ.get("ELEPHANTTAVERN_DATA_DIR") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / APP_NAME
        if sys.platform == "win32":
            roaming = os.environ.get("APPDATA")
            base = Path(roaming) if roaming else (Path.home() / "AppData" / "Roaming")
            return base / APP_NAME
        return Path.home() / ".local" / "share" / APP_NAME
    return resource_root()


def frontend_dist_dir() -> Path:
    return resource_root() / "frontend" / "dist"


def env_path() -> Path:
    return data_root() / ".env"


def env_example_path() -> Path:
    bundled = resource_root() / ".env.example"
    if bundled.is_file():
        return bundled
    return data_root() / ".env.example"


def _copy_tree_if_missing(src: Path, dest: Path) -> None:
    if not src.exists() or dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dest)
    else:
        shutil.copy2(src, dest)


# These add people and plots, so a world somebody already has never receives them.
_NEW_WORLD_ONLY = frozenset({"characters", "factions.json", "secrets.json", "storylines.json"})


def _copy_missing_files(src: Path, dest: Path, *, skip: frozenset[str] = frozenset()) -> None:
    """Copy files that exist in ``src`` but not ``dest``. Never overwrite."""
    if not src.exists() or not src.is_dir():
        return
    dest.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dest / item.name
        if item.name in skip:
            continue
        if item.is_dir():
            _copy_missing_files(item, target)
        elif item.is_file() and not target.exists():
            shutil.copy2(item, target)


def ensure_data_layout() -> Path:
    """
    Create the writable data tree. When frozen, seed library + showcase worlds
    from the bundle on first launch (never overwrite existing user data).
    """
    root = data_root()
    (root / "saves").mkdir(parents=True, exist_ok=True)
    (root / "worlds").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)

    if is_frozen():
        res = resource_root()
        if not (root / "library").exists():
            # The bundled library is already in the current layout. Without this
            # marker the one-time library migration rewrites the showcase world.
            _copy_tree_if_missing(res / "elephantavern.json", root / "elephantavern.json")
        _copy_tree_if_missing(res / "library", root / "library")
        for wid in _SEED_WORLDS:
            world = root / "worlds" / wid
            if world.exists():
                _copy_missing_files(res / "worlds" / wid, world, skip=_NEW_WORLD_ONLY)
                continue
            _copy_missing_files(res / "worlds" / wid, world)
            # An older library lacks the cards that a fresh copy of the world links to.
            _copy_missing_files(res / "library" / "characters", root / "library" / "characters")
        example = env_example_path()
        dest_env = env_path()
        if example.is_file() and not dest_env.exists():
            shutil.copy2(example, dest_env)
    else:
        (root / "library").mkdir(parents=True, exist_ok=True)

    return root
