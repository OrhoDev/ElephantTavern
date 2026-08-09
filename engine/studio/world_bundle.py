"""ElephantTavern World Archive (.etw) export and import."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import character_storage as cs
from engine.authoring import WORLDS_DIR
from engine.library_ops import ITEMS_FILE, TECHNIQUES_FILE, _read_json, ensure_library
from engine.paths import data_root
from engine.studio.world_authoring import load_config, world_exists

TRACKS_META_FILE = data_root() / "library" / "tracks" / "metadata.json"
ETW_VERSION = 1


def _slugify(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = re.sub(r"[^a-z0-9_]+", "_", s)
    return s.strip("_")


def collect_world_dependencies(world_id: str) -> Dict[str, Dict[str, Any]]:
    """Gather library assets referenced by a world."""
    wid = (world_id or "").strip().lower()
    cfg = load_config(wid)
    deps: Dict[str, Dict[str, Any]] = {
        "techniques": {},
        "items": {},
        "characters": {},
        "tracks": {},
    }

    all_tech = _read_json(TECHNIQUES_FILE)
    for tid in cfg.get("techniques") or []:
        key = str(tid).strip()
        if key and key in all_tech:
            deps["techniques"][key] = all_tech[key]

    all_items = _read_json(ITEMS_FILE)
    for iid in cfg.get("items") or []:
        key = str(iid).strip()
        if key and key in all_items:
            deps["items"][key] = all_items[key]

    tracks_meta = _read_json(TRACKS_META_FILE)
    for tr in cfg.get("tracks") or []:
        key = str(tr).strip()
        if key and key in tracks_meta:
            deps["tracks"][key] = tracks_meta[key]

    seen_chars: set[str] = set()
    for cid in cs.list_world_character_ids(wid):
        entry = cs.load_world_entry(wid, cid)
        link = cs.resolve_link_target(entry or {}, cid) if isinstance(entry, dict) else cid
        lib_id = (link or cid).strip()
        if not lib_id or lib_id in seen_chars:
            continue
        lib_char = cs.load_library_character(lib_id)
        if isinstance(lib_char, dict):
            deps["characters"][lib_id] = lib_char
            seen_chars.add(lib_id)

    return deps


def export_world_bundle(world_id: str, out_path: Path) -> Path:
    """Zip world folder + library dependencies into a .etw archive."""
    wid = (world_id or "").strip().lower()
    wdir = WORLDS_DIR / wid
    if not wdir.is_dir() or not (wdir / "config.json").is_file():
        raise FileNotFoundError(wid)

    manifest = {
        "format": "etw",
        "version": ETW_VERSION,
        "world_id": wid,
        "world_name": load_config(wid).get("world_name") or wid,
    }
    deps = collect_world_dependencies(wid)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for fp in wdir.rglob("*"):
            if fp.is_file():
                arc = f"world/{fp.relative_to(wdir).as_posix()}"
                zf.write(fp, arc)
        zf.writestr(
            "dependencies/techniques.json",
            json.dumps(deps["techniques"], indent=2, ensure_ascii=False),
        )
        zf.writestr(
            "dependencies/items.json",
            json.dumps(deps["items"], indent=2, ensure_ascii=False),
        )
        zf.writestr(
            "dependencies/characters.json",
            json.dumps(deps["characters"], indent=2, ensure_ascii=False),
        )
        if deps["tracks"]:
            zf.writestr(
                "dependencies/tracks_metadata.json",
                json.dumps(deps["tracks"], indent=2, ensure_ascii=False),
            )
    return out_path


def _merge_dependency_file(
    target_path: Path,
    incoming: Dict[str, Any],
    *,
    skip_existing: bool = True,
) -> List[str]:
    """Import dependency entries; return list of imported IDs."""
    ensure_library()
    current = _read_json(target_path)
    imported: List[str] = []
    for key, val in (incoming or {}).items():
        kid = str(key).strip()
        if not kid:
            continue
        if skip_existing and kid in current:
            continue
        current[kid] = val
        imported.append(kid)
    if imported:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(current, f, indent=2, ensure_ascii=False)
    return imported


def _import_characters_deps(incoming: Dict[str, Any]) -> List[str]:
    imported: List[str] = []
    for key, val in (incoming or {}).items():
        cid = str(key).strip()
        if not cid or not isinstance(val, dict):
            continue
        if cs.load_library_character(cid):
            continue
        cs.save_library_character(cid, val)
        imported.append(cid)
    return imported


def import_world_bundle(
    bundle_path: Path,
    target_world_id: Optional[str] = None,
    *,
    overwrite_world: bool = False,
) -> Dict[str, Any]:
    """Extract .etw archive and merge dependencies into the local library."""
    bundle_path = Path(bundle_path)
    if not bundle_path.is_file():
        raise FileNotFoundError(str(bundle_path))

    with zipfile.ZipFile(bundle_path, "r") as zf:
        try:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid .etw: missing manifest.json") from exc

        source_wid = str(manifest.get("world_id") or "").strip().lower()
        wid = _slugify(target_world_id or source_wid)
        if not wid:
            raise ValueError("Could not determine target world id")

        dest = WORLDS_DIR / wid
        if dest.exists() and not overwrite_world:
            raise FileExistsError(wid)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            zf.extractall(tmp_root)
            world_src = tmp_root / "world"
            if not world_src.is_dir():
                raise ValueError("Invalid .etw: missing world/ directory")

            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(world_src, dest)

            deps_dir = tmp_root / "dependencies"
            tech_imported: List[str] = []
            item_imported: List[str] = []
            char_imported: List[str] = []
            track_imported: List[str] = []

            tech_file = deps_dir / "techniques.json"
            if tech_file.is_file():
                tech_imported = _merge_dependency_file(TECHNIQUES_FILE, json.loads(tech_file.read_text(encoding="utf-8")))

            items_file = deps_dir / "items.json"
            if items_file.is_file():
                item_imported = _merge_dependency_file(ITEMS_FILE, json.loads(items_file.read_text(encoding="utf-8")))

            chars_file = deps_dir / "characters.json"
            if chars_file.is_file():
                char_imported = _import_characters_deps(json.loads(chars_file.read_text(encoding="utf-8")))

            tracks_file = deps_dir / "tracks_metadata.json"
            if tracks_file.is_file():
                track_imported = _merge_dependency_file(
                    TRACKS_META_FILE,
                    json.loads(tracks_file.read_text(encoding="utf-8")),
                )

    return {
        "status": "imported",
        "world_id": wid,
        "source_world_id": source_wid,
        "imported": {
            "techniques": tech_imported,
            "items": item_imported,
            "characters": char_imported,
            "tracks": track_imported,
        },
    }


def resolve_import_world_id(bundle_path: Path, requested: Optional[str] = None) -> str:
    """Peek manifest world id (for UI confirmation)."""
    with zipfile.ZipFile(Path(bundle_path), "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    source = str(manifest.get("world_id") or "").strip().lower()
    return _slugify(requested or source)
