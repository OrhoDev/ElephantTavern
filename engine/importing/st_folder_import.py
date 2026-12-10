"""Scan and import a SillyTavern ``data/<user>/`` folder in place.

Host-only. Never ZIP. Live play context is not assigned. Regex, instruct
presets, World Info scripts, swipes, and group-glue are not imported.
Extension folders are found separately and are not copied into the library.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.card_parser import PNG_SIGNATURE, CardParseError

LOSS_NOTES = (
    "People, chats, and lore text came across. "
    "Regex, instruct/context presets, World Info scripts, swipes, and group-glue do not run. "
    "Extensions are not copied into the library."
)

# Inventory only. These counts never execute presets, regex, or scripts.
_SCRIPT_KEYS = ("automationId", "automation_id", "script", "stscript")

MAX_SCAN_FILES = 4000
COLLISION_SKIP = "skip"
COLLISION_RENAME = "rename"
COLLISION_OVERWRITE = "overwrite"
_VALID_COLLISION = frozenset({COLLISION_SKIP, COLLISION_RENAME, COLLISION_OVERWRITE})

_CARD_SUFFIXES = {".png", ".json"}
_SKIP_DIR_NAMES = {
    "node_modules",
    ".git",
    "backups",
    "thumbnails",
    "extensions",
    "vector-db",
    "vectors",
}


class StFolderError(ValueError):
    """User-facing SillyTavern folder import failure."""


def browse_directory(title: str = "SillyTavern data folder") -> str:
    """Native folder picker (desktop). Empty string if cancelled."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    try:
        chosen = filedialog.askdirectory(title=title)
    finally:
        try:
            root.destroy()
        except Exception:
            pass
    return str(chosen or "").strip()


def resolve_st_user_root(path: str) -> Path:
    """Accept ST root, ``data/``, or ``data/<user>/`` and return the user folder."""
    raw = str(path or "").strip()
    if not raw:
        raise StFolderError("Paste the path to your SillyTavern data folder.")
    p = Path(raw).expanduser()
    try:
        p = p.resolve()
    except OSError as ex:
        raise StFolderError(f"Could not read that folder: {ex}") from ex
    if not p.is_dir():
        raise StFolderError("That path is not a folder.")

    if _looks_like_user_data(p):
        return p

    nested = p / "default-user"
    if nested.is_dir() and _looks_like_user_data(nested):
        return nested

    data = p / "data"
    if data.is_dir():
        users = [d for d in sorted(data.iterdir()) if d.is_dir() and _looks_like_user_data(d)]
        for name in ("default-user", "user"):
            hit = data / name
            if hit in users:
                return hit
        if len(users) == 1:
            return users[0]
        if users:
            raise StFolderError(
                "That SillyTavern folder has more than one user. "
                "Pick data\\" + users[0].name + " (or another user folder) and try again."
            )

    raise StFolderError(
        "Couldn't find a SillyTavern data folder. "
        "Choose data\\default-user (it should contain characters or chats)."
    )


def _looks_like_user_data(p: Path) -> bool:
    return any(
        (p / name).is_dir()
        for name in ("characters", "chats", "worlds", "User Avatars", "personas")
    )


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def left_behind_lines(omitted: Dict[str, int], *, chat_count: int) -> List[str]:
    """Plain sentences for the import screen. Counts are evidence; the last lines are the rule."""
    lines: List[str] = []
    n = int(omitted.get("instruct_presets") or 0)
    if n:
        lines.append(f"{_plural(n, 'instruct preset', 'instruct presets')} stayed in the folder. They do not run.")
    n = int(omitted.get("context_presets") or 0)
    if n:
        lines.append(f"{_plural(n, 'context preset', 'context presets')} stayed in the folder. They do not run.")
    n = int(omitted.get("regex_scripts") or 0)
    if n:
        lines.append(f"{_plural(n, 'regex script', 'regex scripts')} stayed behind. They do not run.")
    n = int(omitted.get("world_info_scripts") or 0)
    if n:
        lines.append(
            f"{_plural(n, 'World Info script', 'World Info scripts')} stayed behind. "
            "Lore text can come across. The scripts do not run."
        )
    n = int(omitted.get("swipe_alternatives") or 0)
    if n and chat_count:
        lines.append(
            f"{_plural(n, 'swipe alternative', 'swipe alternatives')} stayed in the chat files. "
            "Only the shown line is imported."
        )
    elif n:
        lines.append(
            f"{_plural(n, 'swipe alternative', 'swipe alternatives')} stayed in the chat files."
        )
    n = int(omitted.get("extensions") or 0)
    if n:
        lines.append(
            f"{_plural(n, 'extension', 'extensions')} stayed in the folder. "
            "They are not copied and do not run."
        )
    n = int(omitted.get("groups") or 0)
    if n:
        lines.append(f"{_plural(n, 'group chat', 'group chats')} stayed behind.")
    lines.append(
        "Regex, instruct presets, context presets, World Info scripts, swipe history, and extensions "
        "stay in SillyTavern. They do not run here."
    )
    if chat_count:
        lines.append("Chat text stays in the log. It does not set inventory, health, or location.")
    return lines


def _count_preset_files(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.glob("*.json") if path.is_file())


def _count_extension_dirs(root: Path) -> int:
    folder = root / "extensions"
    if not folder.is_dir():
        return 0
    n = 0
    try:
        children = list(folder.iterdir())
    except OSError:
        return 0
    for path in children:
        if path.is_dir() and path.name not in {"node_modules", ".git"}:
            n += 1
    return n


def _count_group_files(root: Path) -> int:
    folder = root / "groups"
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.glob("*.json") if path.is_file())


def _regex_script_count_in_obj(data: Any) -> int:
    if not isinstance(data, dict):
        return 0
    blobs = [data]
    inner = data.get("data")
    if isinstance(inner, dict):
        blobs.append(inner)
    n = 0
    for blob in blobs:
        exts = blob.get("extensions")
        if not isinstance(exts, dict):
            continue
        scripts = exts.get("regex_scripts")
        if isinstance(scripts, list):
            n += sum(1 for row in scripts if isinstance(row, dict))
    return n


def _regex_in_settings(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict):
        return 0
    n = 0
    buckets = []
    ext = data.get("extension_settings")
    if isinstance(ext, dict):
        buckets.append(ext.get("regex"))
        buckets.append(ext.get("regex_scripts"))
    buckets.append(data.get("regex"))
    buckets.append(data.get("regex_scripts"))
    for rows in buckets:
        if isinstance(rows, list):
            n += sum(1 for row in rows if isinstance(row, dict))
    return n


def _count_regex_files(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    n = 0
    for path in folder.glob("*.json"):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            n += 1
            continue
        if isinstance(data, list):
            n += sum(1 for row in data if isinstance(row, dict)) or 1
            continue
        if isinstance(data, dict):
            counted = _regex_script_count_in_obj(data)
            if counted:
                n += counted
                continue
            rows = data.get("regex") if isinstance(data.get("regex"), list) else data.get("regex_scripts")
            if isinstance(rows, list):
                n += sum(1 for row in rows if isinstance(row, dict)) or 1
                continue
            if data.get("findRegex") or data.get("scriptName"):
                n += 1
                continue
        n += 1
    return n


def _regex_on_card_path(path: Path) -> int:
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return 0
        return _regex_script_count_in_obj(data)
    if path.suffix.lower() != ".png":
        return 0
    try:
        raw = path.read_bytes()
    except OSError:
        return 0
    if not raw.startswith(PNG_SIGNATURE):
        return 0
    try:
        from engine.studio.studio_character_import import extract_chara_from_png

        data = extract_chara_from_png(raw)
    except Exception:
        return 0
    return _regex_script_count_in_obj(data)


def _entry_has_unimported_script(ent: Dict[str, Any]) -> bool:
    for key in _SCRIPT_KEYS:
        val = ent.get(key)
        if isinstance(val, str) and val.strip():
            return True
    triggers = ent.get("triggers")
    if isinstance(triggers, list) and any(triggers):
        return True
    exts = ent.get("extensions")
    if isinstance(exts, dict):
        for key in _SCRIPT_KEYS:
            val = exts.get(key)
            if isinstance(val, str) and val.strip():
                return True
        nested = exts.get("triggers")
        if isinstance(nested, list) and any(nested):
            return True
    return False


def _raw_wi_rows(data: Dict[str, Any]) -> List[Any]:
    raw = data.get("entries")
    if isinstance(raw, dict):
        return list(raw.values())
    if isinstance(raw, list):
        return raw
    return []


def _wi_script_count(data: Dict[str, Any]) -> int:
    return sum(1 for ent in _raw_wi_rows(data) if isinstance(ent, dict) and _entry_has_unimported_script(ent))


def _swipe_extra(obj: Dict[str, Any]) -> int:
    swipes = obj.get("swipes")
    if isinstance(swipes, list) and len(swipes) > 1:
        return len(swipes) - 1
    return 0


def _omitted_counts(
    root: Path,
    *,
    card_regex: int,
    swipe_alternatives: int,
    world_info_scripts: int,
) -> Dict[str, int]:
    return {
        "instruct_presets": _count_preset_files(root / "instruct"),
        "context_presets": _count_preset_files(root / "context"),
        "regex_scripts": int(card_regex) + _regex_in_settings(root / "settings.json") + _count_regex_files(root / "regex"),
        "world_info_scripts": int(world_info_scripts),
        "swipe_alternatives": int(swipe_alternatives),
        "extensions": _count_extension_dirs(root),
        "groups": _count_group_files(root),
    }


def scan_st_folder(path: str) -> Dict[str, Any]:
    """Dry-run inventory. Does not write library, sessions, or GAME_SESSION."""
    root = resolve_st_user_root(path)
    cards, card_regex = _scan_cards(root)
    chats, swipe_n = _scan_chats(root)
    lorebooks, wi_scripts = _scan_worlds(root)
    personas = _scan_personas(root)
    omitted = _omitted_counts(
        root,
        card_regex=card_regex,
        swipe_alternatives=swipe_n,
        world_info_scripts=wi_scripts,
    )
    return {
        "root": str(root),
        "cards": cards,
        "chats": chats,
        "lorebooks": lorebooks,
        "personas": personas,
        "counts": {
            "cards": len(cards),
            "chats": len(chats),
            "lorebooks": len(lorebooks),
            "personas": len(personas),
        },
        "omitted": omitted,
        "left_behind": left_behind_lines(omitted, chat_count=len(chats)),
        "loss": LOSS_NOTES,
    }


def import_st_folder(
    path: str,
    *,
    include_cards: bool = True,
    include_chats: bool = True,
    include_lorebooks: bool = True,
    include_personas: bool = True,
    collision: str = COLLISION_RENAME,
    world_id: str = "standalone",
) -> Dict[str, Any]:
    """Import selected kinds. Never assigns GAME_SESSION."""
    mode = str(collision or COLLISION_RENAME).strip().lower()
    if mode not in _VALID_COLLISION:
        raise StFolderError("Conflict handling must be skip, rename, or overwrite.")
    from engine.ingest import resolve_ingest_world_id

    try:
        wid = resolve_ingest_world_id(world_id)
    except ValueError as ex:
        raise StFolderError(str(ex)) from ex

    preview = scan_st_folder(path)
    root = Path(preview["root"])
    warnings: List[str] = list(preview.get("warnings") or [])
    failures: List[str] = []
    imported_cards: List[Dict[str, Any]] = []
    imported_chats: List[Dict[str, Any]] = []
    imported_lore: List[Dict[str, Any]] = []
    imported_personas: List[Dict[str, Any]] = []
    skipped: List[str] = []
    stem_to_char: Dict[str, str] = {}

    if include_cards:
        for row in preview["cards"]:
            try:
                out, skip_reason = _import_one_card(Path(row["path"]), wid, mode, stem_to_char)
            except Exception as ex:
                msg = f"{row.get('name') or row['path']}: {ex}"
                failures.append(msg)
                warnings.append(msg)
                continue
            if skip_reason:
                skipped.append(skip_reason)
                continue
            if out:
                imported_cards.append(out)

    if include_personas:
        for row in preview["personas"]:
            try:
                out, skip_reason = _import_one_persona(Path(row["path"]), row, mode)
            except Exception as ex:
                msg = f"{row.get('name') or row['path']}: {ex}"
                failures.append(msg)
                warnings.append(msg)
                continue
            if skip_reason:
                skipped.append(skip_reason)
                continue
            if out:
                imported_personas.append(out)

    if include_lorebooks:
        for row in preview["lorebooks"]:
            try:
                out, skip_reason = _import_one_lorebook(Path(row["path"]), row, wid, mode)
            except Exception as ex:
                msg = f"{row.get('name') or row['path']}: {ex}"
                failures.append(msg)
                warnings.append(msg)
                continue
            if skip_reason:
                skipped.append(skip_reason)
                continue
            if out:
                imported_lore.append(out)

    if include_chats:
        for row in preview["chats"]:
            try:
                out = _import_one_chat(Path(row["path"]), row, wid, stem_to_char)
            except Exception as ex:
                msg = f"{row.get('character_folder') or row['path']}: {ex}"
                failures.append(msg)
                warnings.append(msg)
                continue
            if out:
                imported_chats.extend(out)

    clean = not failures
    return {
        "status": "imported" if clean else "partial",
        "success": clean,
        "failures": failures,
        "root": str(root),
        "world_id": wid,
        "cards": imported_cards,
        "chats": imported_chats,
        "lorebooks": imported_lore,
        "personas": imported_personas,
        "skipped": skipped,
        "warnings": _unique(warnings),
        "omitted": preview.get("omitted") or {},
        "left_behind": left_behind_lines(
            preview.get("omitted") or {},
            chat_count=len(imported_chats) if include_chats else 0,
        ),
        "loss": LOSS_NOTES,
        "counts": {
            "cards": len(imported_cards),
            "chats": len(imported_chats),
            "lorebooks": len(imported_lore),
            "personas": len(imported_personas),
            "skipped": len(skipped),
        },
    }


def _scan_cards(root: Path) -> Tuple[List[Dict[str, Any]], int]:
    chars = root / "characters"
    if not chars.is_dir():
        return [], 0
    out: List[Dict[str, Any]] = []
    regex_n = 0
    for path in _iter_files(chars, _CARD_SUFFIXES, contain_root=root):
        name, kind = _card_label(path)
        regex_n += _regex_on_card_path(path)
        out.append(
            {
                "path": str(path),
                "name": name,
                "stem": path.stem,
                "kind": kind,
            }
        )
        if len(out) >= MAX_SCAN_FILES:
            break
    return out, regex_n


def _scan_chats(root: Path) -> Tuple[List[Dict[str, Any]], int]:
    chats_dir = root / "chats"
    if not chats_dir.is_dir():
        return [], 0
    out: List[Dict[str, Any]] = []
    swipes = 0
    for path in _iter_files(chats_dir, {".jsonl"}, contain_root=root):
        folder = path.parent.name if path.parent != chats_dir else ""
        title, n_msg, swipe_n = _jsonl_preview(path)
        swipes += swipe_n
        out.append(
            {
                "path": str(path),
                "character_folder": folder,
                "title": title or path.stem,
                "message_count": n_msg,
            }
        )
        if len(out) >= MAX_SCAN_FILES:
            break
    return out, swipes


def _scan_worlds(root: Path) -> Tuple[List[Dict[str, Any]], int]:
    worlds = root / "worlds"
    extra = root / "worldInfo"
    out: List[Dict[str, Any]] = []
    scripts = 0
    for base in (worlds, extra):
        if not base.is_dir():
            continue
        for path in _iter_files(base, {".json"}, contain_root=root):
            label, n, script_n = _wi_preview(path)
            scripts += script_n
            if n <= 0:
                continue
            out.append(
                {
                    "path": str(path),
                    "name": label or path.stem,
                    "entry_count": n,
                }
            )
            if len(out) >= MAX_SCAN_FILES:
                return out, scripts
    return out, scripts


def _scan_personas(root: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def add(path: Path, name: str, kind: str, description: str = "") -> None:
        if not _path_inside(path, root):
            return
        key = str(path.resolve()) if path.exists() else f"{kind}:{name}"
        if key in seen:
            return
        seen.add(key)
        out.append(
            {
                "path": str(path),
                "name": name or path.stem,
                "kind": kind,
                "description": description,
            }
        )

    personas_json = root / "personas.json"
    if personas_json.is_file():
        for item in _parse_personas_index(personas_json):
            add(Path(item["path"]), item["name"], item["kind"], item.get("description") or "")

    for folder, kind in ((root / "User Avatars", "avatar"), (root / "personas", "json")):
        if not folder.is_dir():
            continue
        for path in _iter_files(folder, {".png", ".json", ".webp"}, contain_root=root):
            if path.name.lower() == "personas.json":
                continue
            name = path.stem
            if path.suffix.lower() == ".json":
                parsed = _json_name(path)
                if parsed:
                    name = parsed
            add(path, name, kind if path.suffix.lower() != ".json" else "json", "")
            if len(out) >= MAX_SCAN_FILES:
                return out
    return out


def _path_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _iter_files(base: Path, suffixes: set[str], *, contain_root: Optional[Path] = None):
    root = contain_root or base
    count = 0
    try:
        entries = list(base.rglob("*"))
    except OSError:
        return
    for path in entries:
        if count >= MAX_SCAN_FILES:
            return
        if not path.is_file():
            continue
        if not _path_inside(path, root):
            continue
        if any(part in _SKIP_DIR_NAMES for part in path.parts):
            continue
        if path.suffix.lower() not in suffixes:
            continue
        count += 1
        yield path


def _card_label(path: Path) -> Tuple[str, str]:
    if path.suffix.lower() == ".png":
        try:
            raw = path.read_bytes()
        except OSError:
            return path.stem, "png"
        if raw.startswith(PNG_SIGNATURE):
            try:
                from engine.studio.studio_character_import import extract_chara_from_png

                data = extract_chara_from_png(raw)
                if isinstance(data, dict):
                    inner = data.get("data") if isinstance(data.get("data"), dict) else data
                    name = str((inner or {}).get("name") or data.get("name") or "").strip()
                    if name:
                        return name, "png"
            except Exception:
                pass
        return path.stem, "png"
    name = _json_name(path) or path.stem
    return name, "json"


def _json_name(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    inner = data.get("data") if isinstance(data.get("data"), dict) else data
    return str((inner or {}).get("name") or data.get("name") or "").strip()


def _jsonl_preview(path: Path) -> Tuple[str, int, int]:
    title = path.stem
    n_msg = 0
    swipes = 0
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace") as f:
            first = f.readline()
            rest = 0
            capped = False
            for line in f:
                rest += 1
                if rest > 20000:
                    capped = True
                    break
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    swipes += _swipe_extra(obj)
            if capped:
                rest = 20000
        n_msg = rest
        try:
            header = json.loads(first)
            if isinstance(header, dict):
                meta = header.get("chat_metadata")
                note = meta.get("note") if isinstance(meta, dict) else ""
                title = str(header.get("character_name") or note or title)
        except json.JSONDecodeError:
            n_msg = rest + (1 if first.strip() else 0)
    except OSError:
        pass
    return title, n_msg, swipes


def _wi_preview(path: Path) -> Tuple[str, int, int]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "", 0, 0
    if not isinstance(data, dict):
        return "", 0, 0
    scripts = _wi_script_count(data)
    if data.get("first_mes") or data.get("spec") in {"chara_card_v2", "chara_card_v3"}:
        return "", 0, scripts
    entries = _wi_entries(data)
    name = str(data.get("name") or data.get("description") or path.stem).strip()
    return name, len(entries), scripts


def _wi_entries(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = data.get("entries")
    rows: List[Any]
    if isinstance(raw, dict):
        rows = list(raw.values())
    elif isinstance(raw, list):
        rows = raw
    else:
        return []
    from engine.card_ingestor import _parse_character_book_entries

    normalized = []
    for ent in rows:
        if not isinstance(ent, dict):
            continue
        row = dict(ent)
        if "keys" not in row:
            keys = row.get("key")
            if isinstance(keys, list):
                row["keys"] = keys
            elif keys:
                row["keys"] = [keys]
        if "enabled" not in row and "disable" in row:
            row["enabled"] = not bool(row.get("disable"))
        if row.get("insertion_order") is None and row.get("order") is not None:
            row["insertion_order"] = row.get("order")
        normalized.append(row)
    warnings: List[str] = []
    return _parse_character_book_entries({"entries": normalized}, warnings)


def _parse_personas_index(path: Path) -> List[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    bucket: Any = data
    if isinstance(data, dict):
        bucket = data.get("personas") if isinstance(data.get("personas"), (dict, list)) else data
    items: List[Dict[str, Any]] = []
    rows: List[Any]
    if isinstance(bucket, dict):
        rows = list(bucket.values())
    elif isinstance(bucket, list):
        rows = bucket
    else:
        return []
    avatars = path.parent / "User Avatars"
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        avatar = str(row.get("avatar") or row.get("img") or "").strip()
        desc = str(row.get("description") or row.get("persona") or "").strip()
        file_path = path
        kind = "index"
        if avatar:
            cand = avatars / avatar
            if cand.is_file():
                file_path = cand
                kind = "avatar"
        items.append(
            {
                "path": str(file_path),
                "name": name or Path(file_path).stem,
                "kind": kind,
                "description": desc,
            }
        )
    return items


def _used_ids() -> set[str]:
    from engine import character_storage as cs

    return {str(x).strip().lower() for x in (cs.list_library_character_ids() or []) if str(x).strip()}


def _import_one_card(
    path: Path,
    world_id: str,
    collision: str,
    stem_to_char: Dict[str, str],
) -> Tuple[Optional[Dict[str, Any]], str]:
    from engine.authoring import slugify
    from engine.studio.studio_character_import import import_sillytavern_card_bytes

    name, _kind = _card_label(path)
    slug = slugify(name) or slugify(path.stem) or "character"
    used = _used_ids()
    if collision == COLLISION_SKIP and slug in used:
        stem_to_char[path.stem.lower()] = slug
        stem_to_char[slug] = slug
        return None, f"Skipped existing character '{name}'"
    try:
        raw = path.read_bytes()
    except OSError as ex:
        raise StFolderError(f"Could not read {path.name}: {ex}") from ex
    if not raw:
        return None, f"Skipped empty file {path.name}"
    overwrite = collision == COLLISION_OVERWRITE
    try:
        out = import_sillytavern_card_bytes(
            raw,
            world_id,
            char_id=slug if overwrite else None,
            overwrite=overwrite,
        )
    except CardParseError as ex:
        raise StFolderError(str(ex)) from ex
    cid = str(out.get("char_id") or slug)
    stem_to_char[path.stem.lower()] = cid
    stem_to_char[slug] = cid
    stem_to_char[str(out.get("name") or name).strip().lower()] = cid
    return {
        "char_id": cid,
        "name": out.get("name") or name,
        "world_id": out.get("world_id") or world_id,
        "collision_policy": out.get("collision_policy"),
        "lore_count": out.get("lore_count") or 0,
    }, ""


def _import_one_persona(
    path: Path,
    row: Dict[str, Any],
    collision: str,
) -> Tuple[Optional[Dict[str, Any]], str]:
    from engine.authoring import slugify
    from engine.studio.library_manager import save_studio_character
    from engine.studio.studio_character_import import allocate_unique_char_key
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    name = str(row.get("name") or path.stem).strip() or path.stem
    slug = slugify(name) or "persona"
    used = _used_ids()
    cid = slug
    if cid in used:
        if collision == COLLISION_SKIP:
            return None, f"Skipped existing persona '{name}'"
        if collision == COLLISION_RENAME:
            cid = allocate_unique_char_key("standalone", name)
    desc = str(row.get("description") or "").strip()
    png_bytes: Optional[bytes] = None
    if str(row.get("kind") or "") == "index" or path.name.lower() == "personas.json":
        char = {
            "name": name,
            "type": "persona",
            "description": desc or "Imported from SillyTavern.",
            "personality": desc or "Not specified.",
            "import_source": "Imported from SillyTavern persona",
            "meta_import_source": "Imported from SillyTavern persona",
        }
        save_studio_character("standalone", cid, char, is_override=False)
        return {"char_id": cid, "name": name, "world_id": "standalone"}, ""
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            name = str(data.get("name") or name).strip() or name
            desc = str(
                data.get("description")
                or data.get("persona")
                or data.get("personality")
                or desc
            ).strip()
    elif path.suffix.lower() in {".png", ".webp"}:
        try:
            png_bytes = path.read_bytes()
        except OSError:
            png_bytes = None
        if png_bytes and png_bytes.startswith(PNG_SIGNATURE):
            try:
                from engine.studio.studio_character_import import extract_chara_from_png

                embedded = extract_chara_from_png(png_bytes)
                if isinstance(embedded, dict):
                    inner = embedded.get("data") if isinstance(embedded.get("data"), dict) else embedded
                    name = str((inner or {}).get("name") or name).strip() or name
                    desc = str((inner or {}).get("description") or desc).strip()
            except Exception:
                pass

    char = {
        "name": name,
        "type": "persona",
        "description": desc or "Imported from SillyTavern.",
        "personality": desc or "Not specified.",
        "import_source": "Imported from SillyTavern persona",
        "meta_import_source": "Imported from SillyTavern persona",
    }
    save_studio_character("standalone", cid, char, is_override=False)
    if png_bytes and png_bytes.startswith(PNG_SIGNATURE):
        try:
            from engine.studio.studio_character_import import _write_card_portrait_png

            _write_card_portrait_png("standalone", cid, png_bytes)
        except Exception:
            pass
    return {"char_id": cid, "name": name, "world_id": "standalone"}, ""


def _import_one_lorebook(
    path: Path,
    row: Dict[str, Any],
    world_id: str,
    collision: str,
) -> Tuple[Optional[Dict[str, Any]], str]:
    from engine.authoring import slugify, WORLDS_DIR
    from engine.card_ingestor import _write_lorebook
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as ex:
        raise StFolderError(f"Could not read lorebook {path.name}: {ex}") from ex
    if not isinstance(data, dict):
        return None, f"Skipped lorebook {path.name} (not an object)"
    entries = _wi_entries(data)
    if not entries:
        return None, f"Skipped lorebook {path.name} (no entries)"
    name = str(row.get("name") or data.get("name") or path.stem).strip() or path.stem
    slug = slugify(f"st_{name}") or "st_worldinfo"
    dest = WORLDS_DIR / world_id / "lorebooks" / f"{slug}.json"
    if dest.is_file() and collision == COLLISION_SKIP:
        return None, f"Skipped existing lorebook '{name}'"
    if dest.is_file() and collision == COLLISION_RENAME:
        n = 2
        while True:
            alt = f"{slug}_{n}"
            if not (WORLDS_DIR / world_id / "lorebooks" / f"{alt}.json").is_file():
                slug = alt
                break
            n += 1
    _write_lorebook(world_id, slug, entries)
    return {"id": slug, "name": name, "entry_count": len(entries), "world_id": world_id}, ""


def _import_one_chat(
    path: Path,
    row: Dict[str, Any],
    world_id: str,
    stem_to_char: Dict[str, str],
) -> List[Dict[str, Any]]:
    from engine.chat_import import ChatImportError, import_chats_to_sessions, parse_chat_upload

    try:
        raw = path.read_bytes()
    except OSError as ex:
        raise StFolderError(f"Could not read chat {path.name}: {ex}") from ex
    folder = str(row.get("character_folder") or "").strip()
    bind = ""
    if folder:
        bind = stem_to_char.get(folder.lower()) or ""
    try:
        parsed = parse_chat_upload(raw, path.name)
        out = import_chats_to_sessions(
            parsed,
            bind_char_id=bind,
            bind_world_id=world_id,
        )
    except ChatImportError as ex:
        raise StFolderError(str(ex)) from ex
    sessions = out.get("sessions") if isinstance(out, dict) else None
    return list(sessions or [])


def _unique(rows: List[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for row in rows:
        s = str(row or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out
