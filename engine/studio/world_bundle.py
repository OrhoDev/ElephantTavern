"""ElephantTavern World Archive (.etw) export and import."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import character_storage as cs
from engine.atomic_io import write_json_atomic
from engine.authoring import WORLDS_DIR, contained_world_dir
from engine.library_ops import ITEMS_FILE, TECHNIQUES_FILE, _read_json, ensure_library
from engine.paths import data_root
from engine.studio.world_authoring import load_config

TRACKS_META_FILE = data_root() / "library" / "tracks" / "metadata.json"
ETW_VERSION = 1
# A world carries its music, and one track may be 80 MB. Still capped, so a small
# archive cannot unpack into a full disk.
MAX_WORLD_FILE = 100 * 1024 * 1024
MAX_WORLD_BUNDLE = 500 * 1024 * 1024


def _resolve_import_dest(target_world_id: Optional[str], source_wid: str) -> tuple[Path, str]:
    """Canonical ``worlds/<slug>`` for an import.

    ``SLUG_RE`` (via :func:`contained_world_dir`) allows hyphens, so
    ``my-campaign`` stays ``my-campaign``. An explicit target that is already
    a valid slug is used unchanged. An invalid target is rejected instead of
    being rewritten into a different directory.
    """
    requested = str(target_world_id or "").strip().lower()
    chosen = requested or str(source_wid or "").strip().lower()
    if not chosen:
        raise ValueError("Could not determine target world id")
    dest = contained_world_dir(chosen, WORLDS_DIR)
    return dest, dest.name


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
    with zipfile.ZipFile(out_path, "r") as zf:
        try:
            _reject_unsafe_archive(zf)
        except ValueError as exc:
            raise ValueError(
                f"This world is too big to import again, so it was not exported. {exc} "
                f"A world can hold {MAX_WORLD_BUNDLE // 1024**2} MB, with music."
            ) from exc
    return out_path


def _merge_dependency_file(
    target_path: Path,
    incoming: Dict[str, Any],
    *,
    skip_existing: bool = True,
) -> tuple[List[str], List[str]]:
    """Import dependency entries; return imported IDs, and IDs where a different
    entry was already here and stayed."""
    ensure_library()
    current = _read_json(target_path)
    imported: List[str] = []
    kept: List[str] = []
    for key, val in (incoming or {}).items():
        kid = str(key).strip()
        if not kid:
            continue
        if skip_existing and kid in current:
            if current[kid] != val:
                kept.append(kid)
            continue
        current[kid] = val
        imported.append(kid)
    if imported:
        write_json_atomic(target_path, current)
    return imported, kept


def _pin_bundled_character(world_src: Path, lib_id: str, bundled: Dict[str, Any]) -> bool:
    """Give the imported world its own copy of a card this library has differently.

    Written as a world override, so neither the library card nor the world changes
    the other. False when no entry file links to the card.
    """
    pinned = False
    for path in (world_src / "characters").glob("*.json"):
        entry = _read_json(path)
        if not isinstance(entry, dict) or entry.get("is_override"):
            continue
        link = cs.resolve_link_target(entry, path.stem)
        if (link or (path.stem if cs.is_world_stub_entry(entry) else "")) != lib_id:
            continue
        card = cs.apply_character_patch(bundled, entry.get("_patch") or {})
        write_json_atomic(path, {**card, "is_override": True})
        pinned = True
    return pinned


def _import_characters_deps(
    incoming: Dict[str, Any], world_src: Path
) -> tuple[List[str], List[str], List[str]]:
    """Return imported IDs, IDs the world got its own copy of, and IDs kept as they were."""
    imported: List[str] = []
    pinned: List[str] = []
    kept: List[str] = []
    for key, val in (incoming or {}).items():
        cid = str(key).strip()
        if not cid or not isinstance(val, dict):
            continue
        mine = cs.load_library_character(cid)
        if mine:
            bundled = cs.sync_character_relationship_fields(cs.fold_personality(val))
            if mine != bundled:
                if _pin_bundled_character(world_src, cid, bundled):
                    pinned.append(cid)
                elif (world_src / "characters.json").is_file():
                    kept.append(cid)  # old one-file cast: its links read the library card
            continue
        cs.save_library_character(cid, val)
        imported.append(cid)
    return imported, pinned, kept


def _reject_unsafe_archive(zf: zipfile.ZipFile) -> None:
    """Same member, path, and uncompressed-size checks as chat archives, sized for a world."""
    from engine.chat_import import ChatImportError
    from engine.importing.chat_archives import _assert_zip_safe

    try:
        _assert_zip_safe(zf, max_file=MAX_WORLD_FILE, max_total=MAX_WORLD_BUNDLE)
    except ChatImportError as exc:
        raise ValueError(str(exc)) from exc


def _safe_member_dest(tmp_root: Path, name: str) -> Path:
    rel = (name or "").replace("\\", "/").strip()
    if not rel or rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":"):
        raise ValueError("Unsafe path in archive.")
    parts = [part for part in rel.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        raise ValueError("Unsafe path in archive.")
    root = tmp_root.resolve()
    dest = root.joinpath(*parts).resolve()
    if dest != root and root not in dest.parents:
        raise ValueError("Unsafe path in archive.")
    return dest


def _extract_zip_safely(zf: zipfile.ZipFile, tmp_root: Path) -> None:
    """Write archive members only after each destination is inside ``tmp_root``."""
    _reject_unsafe_archive(zf)
    tmp_root.mkdir(parents=True, exist_ok=True)
    for info in zf.infolist():
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError("Unsafe path in archive.")
        name = info.filename or ""
        if name.endswith("/") or info.is_dir():
            stripped = name.strip("/")
            if stripped:
                _safe_member_dest(tmp_root, stripped).mkdir(parents=True, exist_ok=True)
            continue
        dest = _safe_member_dest(tmp_root, name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, "r") as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)


def _discard_tree(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _restore_interrupted_replace(dest: Path) -> None:
    """Put a world back if a previous swap died after moving it aside.

    The live directory is renamed away only for the instant between two
    ``os.replace`` calls. If that second rename never happens, the previous
    world is the sibling backup and ``dest`` is missing until this runs.
    """
    backup = dest.parent / f".{dest.name}.etw-prev"
    if not dest.exists() and backup.is_dir():
        os.replace(backup, dest)


def _swap_staged_world(staging: Path, dest: Path, backup: Path) -> None:
    """Move ``staging`` onto ``dest``. On failure ``dest`` is the previous world."""
    if not dest.exists():
        os.replace(staging, dest)
        return

    _discard_tree(backup)
    os.replace(dest, backup)
    try:
        os.replace(staging, dest)
    except Exception:
        if not dest.exists() and backup.exists():
            os.replace(backup, dest)
        raise
    try:
        _discard_tree(backup)
    except OSError:
        # The new tree is already at ``dest``. Keeping the backup is safer
        # than failing the import and inviting a retry to delete it.
        return


def _install_world_tree(src: Path, dest: Path) -> None:
    """Install ``src`` as ``dest`` only after a full sibling copy exists.

    The live world is not removed up front. A failed copy leaves it in place.
    A failed swap renames it back. Callers merge library dependencies before
    this so a merge error never moves the live folder.
    """
    if not src.is_dir():
        raise ValueError("Invalid .etw: missing world/ directory")
    if src.resolve() == dest.resolve():
        raise ValueError("Refusing to install a world onto its own directory")

    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.parent / f".{dest.name}.etw-new"
    backup = dest.parent / f".{dest.name}.etw-prev"
    _discard_tree(staging)
    try:
        shutil.copytree(src, staging)
    except Exception:
        _discard_tree(staging)
        raise
    try:
        _swap_staged_world(staging, dest, backup)
    except Exception:
        _discard_tree(staging)
        raise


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
        _reject_unsafe_archive(zf)
        try:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid .etw: missing manifest.json") from exc

        source_wid = str(manifest.get("world_id") or "").strip().lower()
        dest, wid = _resolve_import_dest(target_world_id, source_wid)
        _restore_interrupted_replace(dest)
        # Opening a chat of a world that is not here leaves a folder without a config.
        if (dest / "config.json").is_file() and not overwrite_world:
            raise FileExistsError(wid)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _extract_zip_safely(zf, tmp_root)
            world_src = tmp_root / "world"
            if not world_src.is_dir():
                raise ValueError("Invalid .etw: missing world/ directory")

            deps_dir = tmp_root / "dependencies"
            tech_imported: List[str] = []
            item_imported: List[str] = []
            char_imported: List[str] = []
            track_imported: List[str] = []
            char_pinned: List[str] = []
            kept: Dict[str, List[str]] = {"techniques": [], "items": [], "characters": [], "tracks": []}

            tech_file = deps_dir / "techniques.json"
            if tech_file.is_file():
                tech_imported, kept["techniques"] = _merge_dependency_file(TECHNIQUES_FILE, json.loads(tech_file.read_text(encoding="utf-8")))

            items_file = deps_dir / "items.json"
            if items_file.is_file():
                item_imported, kept["items"] = _merge_dependency_file(ITEMS_FILE, json.loads(items_file.read_text(encoding="utf-8")))

            chars_file = deps_dir / "characters.json"
            if chars_file.is_file():
                char_imported, char_pinned, kept["characters"] = _import_characters_deps(
                    json.loads(chars_file.read_text(encoding="utf-8")), world_src
                )

            tracks_file = deps_dir / "tracks_metadata.json"
            if tracks_file.is_file():
                track_imported, kept["tracks"] = _merge_dependency_file(
                    TRACKS_META_FILE,
                    json.loads(tracks_file.read_text(encoding="utf-8")),
                )

            # Live folder moves only after deps merge. A merge error leaves it.
            _install_world_tree(world_src, dest)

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
        # Same id, different content: the library entry on this computer stayed.
        "world_copies": char_pinned,
        "kept": kept,
    }
