"""Find SillyTavern extensions next to a folder the user already pointed at.

Does not execute JavaScript and does not copy files. A SillyTavern install keeps
third-party extensions in ``public/scripts/extensions/third-party``. A user data
folder (``data/<user>``) is a few levels below that, so discovery walks parents.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

_SKIP_DIRS = {
    "node_modules",
    ".git",
    "dist",
    "build",
    "backups",
    "thumbnails",
    "vector-db",
    "vectors",
}


class StDiscoverError(ValueError):
    """The path cannot be searched for extensions."""


def discover_extensions(path: str) -> Dict[str, object]:
    """Return manifest summaries for extension folders found from ``path``."""
    raw = str(path or "").strip()
    if not raw:
        raise StDiscoverError("Paste a SillyTavern folder first.")
    start = Path(raw).expanduser()
    try:
        start = start.resolve()
    except OSError as ex:
        raise StDiscoverError(f"Could not read that folder: {ex}") from ex
    if not start.is_dir():
        raise StDiscoverError("That path is not a folder.")

    items = [_summarize(folder) for folder in _collect(start)]
    items.sort(key=lambda row: (int(row["loading_order"]), str(row["name"]).lower()))
    return {"source": str(start), "extensions": items}


def _collect(start: Path) -> List[Path]:
    if (start / "manifest.json").is_file():
        return [start]

    # Only the folder they picked gets a loose ``extensions`` scan. Parents are
    # checked for the SillyTavern install layout so ``data/<user>`` still finds
    # ``public/scripts/extensions/third-party`` without walking the whole disk.
    search_dirs: List[Path] = [start, start / "extensions"]
    current = start
    for _ in range(6):
        search_dirs.append(current / "public" / "scripts" / "extensions" / "third-party")
        if current.parent == current:
            break
        current = current.parent

    found: List[Path] = []
    seen = set()
    for directory in search_dirs:
        for folder in _extension_children(directory):
            key = str(folder).lower()
            if key in seen:
                continue
            seen.add(key)
            found.append(folder)
    return found


def _extension_children(directory: Path) -> List[Path]:
    if not directory.is_dir():
        return []
    # public/scripts/extensions holds built-ins plus third-party. Only the
    # third-party folder is the user's install; one extension is still found
    # when they point at that folder directly (manifest.json on start).
    if directory.name == "extensions" and (directory / "third-party").is_dir():
        directory = directory / "third-party"
    try:
        children = list(directory.iterdir())
    except OSError:
        return []
    out = []
    for child in children:
        if not child.is_dir() or child.name.startswith(".") or child.name in _SKIP_DIRS:
            continue
        if child.name == "third-party":
            out.extend(_extension_children(child))
            continue
        if (child / "manifest.json").is_file():
            out.append(child.resolve())
    return out


def _summarize(folder: Path) -> Dict[str, object]:
    manifest = _read_manifest(folder)
    name = folder.name
    display = str(manifest.get("display_name") or name).strip() or name
    js = str(manifest.get("js") or "index.js").lstrip("/") or "index.js"
    try:
        loading_order = int(manifest.get("loading_order") or 100)
    except (TypeError, ValueError):
        loading_order = 100
    requires = manifest.get("requires")
    needs_server = bool(requires) and requires != []
    script = folder / js
    runnable = True
    reason = ""
    if needs_server:
        runnable = False
        reason = "Needs a SillyTavern server plugin"
    elif not script.is_file():
        runnable = False
        reason = "No script file in that folder"
    return {
        "name": name,
        "display_name": display,
        "path": str(folder),
        "loading_order": loading_order,
        "runnable": runnable,
        "reason": reason,
        "js": js,
    }


def _read_manifest(folder: Path) -> dict:
    try:
        raw = json.loads((folder / "manifest.json").read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}
