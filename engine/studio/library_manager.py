import copy
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime
from engine.authoring import WORLDS_DIR, list_world_ids
from engine import character_storage as cs
from engine.studio.media_manager import (
    find_portrait_path,
    library_portraits_dir,
    remove_existing_portrait_variants,
    resolve_play_portrait_url,
)
from engine.studio.world_authoring import ensure_standalone_world, world_exists

STANDALONE_SLUG = cs.STANDALONE_SLUG


def library_characters_path() -> Path:
    return cs.library_characters_path()


def migrate_characters_to_library() -> None:
    """Legacy world-embedded cards → library (pre file-per-char migration)."""
    cs.migrate_monolithic_if_needed()
    lib_path = library_characters_path()
    try:
        with open(lib_path, "r", encoding="utf-8") as f:
            import json
            lib_chars = json.load(f)
    except Exception:
        lib_chars = {}

    changed_lib = False

    for wid in list_world_ids():
        wpath = cs.world_legacy_characters_path(wid)
        if not wpath.is_file():
            continue
        try:
            with open(wpath, "r", encoding="utf-8") as f:
                import json
                world_chars = json.load(f)
        except Exception:
            continue

        changed_world = False
        new_world_chars: Dict[str, Any] = {}

        for cid, cdata in world_chars.items():
            if not isinstance(cdata, dict):
                continue

            if not cdata or cdata.get("is_override"):
                new_world_chars[cid] = cdata
                continue

            base_cid = cid
            if base_cid in lib_chars or cs.load_library_character(base_cid):
                base_cid = f"{cid}_{wid}"

            cdata.pop("is_override", None)
            cs.save_library_character(base_cid, cdata)
            changed_lib = True

            new_world_chars[base_cid] = {}
            changed_world = True

            old_port = find_portrait_path(wid, cid)
            if old_port:
                new_port = library_portraits_dir() / f"{base_cid}{old_port.suffix}"
                try:
                    shutil.move(str(old_port), str(new_port))
                except Exception:
                    pass

        if changed_world:
            from engine.atomic_io import write_json_atomic

            write_json_atomic(wpath, new_world_chars)

    if changed_lib:
        pass  # library now per-file via save_library_character


def worlds_linked_to_character(char_id: str, *, index=None) -> List[str]:
    return cs.worlds_linked_to_character(char_id, index=index)


def character_link_mode(world_id: str, char_id: str) -> str:
    return cs.character_link_mode(world_id, char_id)


def list_studio_characters() -> List[Dict[str, Any]]:
    ensure_standalone_world()
    cs.migrate_monolithic_if_needed()
    rows: List[Dict[str, Any]] = []

    lib_dir = cs.library_characters_dir()
    try:
        mtime = datetime.fromtimestamp(lib_dir.stat().st_mtime).isoformat()
    except Exception:
        mtime = ""

    for char_key in cs.list_library_character_ids():
        cdata = cs.load_library_character(char_key)
        if not isinstance(cdata, dict):
            continue
        name = (cdata.get("name") or char_key or "?").strip()
        pu = resolve_play_portrait_url(cdata.get("portrait"), "standalone", str(char_key)) or ""
        linked_worlds = worlds_linked_to_character(str(char_key))
        rows.append(
            {
                "char_id": str(char_key),
                "name": name,
                "type": str(cdata.get("type") or "character"),
                "world_id": "standalone",
                "portrait_url": pu,
                "last_modified": mtime,
                "linked_worlds": linked_worlds,
            }
        )
    rows.sort(key=lambda r: r.get("last_modified") or "", reverse=True)
    return rows


def list_personas() -> List[Dict[str, Any]]:
    ensure_standalone_world()
    cs.migrate_monolithic_if_needed()
    out: List[Dict[str, Any]] = []

    for char_key in cs.list_library_character_ids():
        cdata = cs.load_library_character(char_key)
        if not isinstance(cdata, dict):
            continue
        if str(cdata.get("type") or "").strip().lower() != "persona":
            continue

        out.append(
            {
                "char_id": str(char_key),
                "name": str(cdata.get("name") or char_key or "").strip() or str(char_key),
                "type": "persona",
                "world_id": "standalone",
                "portrait_url": resolve_play_portrait_url(
                    cdata.get("portrait"), "standalone", str(char_key)
                )
                or "",
                "background": str(cdata.get("background") or "").strip(),
                "default_persona": cdata.get("default_persona") is True,
                "is_default": cdata.get("default_persona") is True,
            }
        )
    out.sort(key=lambda r: (r.get("name") or "").lower())
    return out


def get_default_persona_id() -> Optional[str]:
    """Return the globally marked default persona id, if any."""
    for char_key in cs.list_library_character_ids():
        cdata = cs.load_library_character(char_key)
        if not isinstance(cdata, dict):
            continue
        if str(cdata.get("type") or "").strip().lower() != "persona":
            continue
        if cdata.get("default_persona") is True:
            return str(char_key).strip()
    return None


def _clear_default_persona_except(keep_char_id: str) -> None:
    keep = (keep_char_id or "").strip()
    for char_key in cs.list_library_character_ids():
        ck = str(char_key).strip()
        if not ck or ck == keep:
            continue
        cdata = cs.load_library_character(ck)
        if not isinstance(cdata, dict):
            continue
        if str(cdata.get("type") or "").strip().lower() != "persona":
            continue
        if not cdata.get("default_persona"):
            continue
        updated = dict(cdata)
        updated.pop("default_persona", None)
        from engine.character_storage import _safe_char_filename, _write_json, library_characters_dir, sync_character_relationship_fields

        _write_json(
            library_characters_dir() / _safe_char_filename(ck),
            sync_character_relationship_fields(updated),
        )


def find_persona_by_id(persona_id: str) -> Optional[Dict[str, Any]]:
    pid = (persona_id or "").strip()
    if not pid:
        return None
    for p in list_personas():
        if str(p.get("char_id") or "").strip() == pid:
            char_id = str(p.get("char_id") or "").strip()
            if not char_id:
                continue
            c = load_character("standalone", char_id)
            if isinstance(c, dict):
                return {"world_id": "standalone", "char_id": char_id, "character": c}
    return None


def ensure_standalone_character_key(char_key: str) -> None:
    ensure_standalone_world()
    key = (char_key or "").strip()
    if not key:
        return
    if cs.load_world_entry(STANDALONE_SLUG, key) is None:
        cs.link_world_stub(STANDALONE_SLUG, key)


def ensure_standalone_chat_clone(source_world_id: str, char_id: str) -> Dict[str, str]:
    src_w = (source_world_id or "").strip().lower()
    src_id = (char_id or "").strip()
    if not src_id:
        raise ValueError("char_id required")
    if not src_w:
        src_w = STANDALONE_SLUG

    if src_w == STANDALONE_SLUG and src_id.endswith("_standalone"):
        ensure_standalone_character_key(src_id)
        return {"char_id": src_id, "world_id": STANDALONE_SLUG}

    clone_id = f"{src_id}_{src_w}_standalone" if src_w != STANDALONE_SLUG else f"{src_id}_standalone"
    clone_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", clone_id).strip("_").lower()
    if not clone_id:
        raise ValueError("invalid clone id")

    existing = load_character(STANDALONE_SLUG, clone_id)
    if not isinstance(existing, dict):
        src_char = load_character(src_w, src_id)
        if not isinstance(src_char, dict):
            raise FileNotFoundError(f"Character '{src_id}' not found in world '{src_w}'")
        clone_char = dict(src_char)
        clone_char.pop("is_override", None)
        save_studio_character(STANDALONE_SLUG, clone_id, clone_char, is_override=False)

    ensure_standalone_character_key(clone_id)

    src_port = find_portrait_path(src_w, src_id)
    if src_port:
        dst = library_portraits_dir() / f"{clone_id}{src_port.suffix.lower()}"
        if not dst.is_file():
            remove_existing_portrait_variants(STANDALONE_SLUG, clone_id)
            try:
                shutil.copy2(str(src_port), str(dst))
            except Exception:
                pass
    return {"char_id": clone_id, "world_id": STANDALONE_SLUG}


def load_character(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    return cs.load_character(world_id, char_id)


def save_studio_character(world_id: str, char_key: str, character: Dict[str, Any], is_override: bool = False) -> None:
    wid = (world_id or "").strip().lower()
    ck = (char_key or "").strip()
    is_standalone = not wid or wid == STANDALONE_SLUG

    if is_standalone:
        cleaned = dict(character)
        char_type = str(cleaned.get("type") or "").strip().lower()
        if char_type == "persona":
            if cleaned.get("default_persona") is True:
                _clear_default_persona_except(ck)
            else:
                cleaned.pop("default_persona", None)
        else:
            cleaned.pop("default_persona", None)
        cs.save_library_character(ck, cleaned)
        if cs.load_world_entry(STANDALONE_SLUG, ck) is None:
            cs.link_world_stub(STANDALONE_SLUG, ck)
        return

    char_type = str(character.get("type") or "").strip().lower()
    if char_type == "persona":
        from engine.player_instance import _MECHANICS_PATCH_KEYS

        entry = cs.load_world_entry(wid, ck)
        if entry is None:
            provision_persona_world_instance(wid, ck)
            entry = cs.load_world_entry(wid, ck)

        mind = dict(character)
        for key in _MECHANICS_PATCH_KEYS:
            mind.pop(key, None)
        mind.pop("persona_instance", None)
        cs.save_library_character(ck, mind)
        if cs.load_world_entry(STANDALONE_SLUG, ck) is None:
            cs.link_world_stub(STANDALONE_SLUG, ck)

        base = cs.load_library_character(ck)
        if not isinstance(base, dict):
            cs.save_world_override(wid, ck, character)
            return

        patch_body = cs.compute_character_patch(base, character)
        cs.save_world_patch(wid, ck, ck, patch_body)
        return

    entry = cs.load_world_entry(wid, ck)
    mode = cs.character_link_mode(wid, ck) if entry is not None else "missing"

    if is_override or mode == "override":
        cs.save_world_override(wid, ck, character)
        _auto_link_character_grants(wid, ck, character)
        return

    link_target = cs.resolve_link_target(entry or {}, ck) if entry is not None else ""
    if not link_target:
        if mode == "legacy":
            cs.save_world_override(wid, ck, character)
            _auto_link_character_grants(wid, ck, character)
            return
        cs.save_library_character(ck, character)
        if entry is None:
            cs.link_world_stub(wid, ck)
        _auto_link_character_grants(wid, ck, character)
        return

    sheet = cs.sheet_updates(character)
    if sheet:
        cs.save_library_character(link_target, sheet)
    base = cs.load_library_character(link_target)
    if not isinstance(base, dict):
        cs.save_world_override(wid, ck, character)
        _auto_link_character_grants(wid, ck, character)
        return

    patch_body = cs.compute_character_patch(base, character)
    cs.save_world_patch(wid, ck, link_target, patch_body)
    _auto_link_character_grants(wid, ck, character)


def _auto_link_character_grants(world_id: str, char_key: str, character: Dict[str, Any]) -> None:
    """Add technique/item ids from character grants to world allow-lists when missing."""
    from engine.character_storage import _inventory_item_key
    from engine.library_ops import link_item, link_technique
    from engine.studio.world_authoring import load_config, world_exists

    wid = (world_id or "").strip().lower()
    if not wid or wid == STANDALONE_SLUG or not world_exists(wid):
        return
    if str(character.get("type") or "").strip().lower() == "persona":
        return

    cfg = load_config(wid)
    allowed_tech = {str(x).strip() for x in (cfg.get("techniques") or []) if str(x).strip()}
    allowed_items = {str(x).strip() for x in (cfg.get("items") or []) if str(x).strip()}

    for tid in character.get("base_techniques") or []:
        tid_s = str(tid).strip()
        if tid_s and tid_s not in allowed_tech:
            try:
                link_technique(tid_s, world_id=wid)
                allowed_tech.add(tid_s)
            except KeyError:
                pass

    for item in character.get("inventory") or []:
        iid = _inventory_item_key(item)
        if not iid:
            continue
        lib_key = str(item.get("id") if isinstance(item, dict) and item.get("id") else iid).strip()
        if lib_key and lib_key not in allowed_items:
            try:
                link_item(lib_key, world_id=wid)
                allowed_items.add(lib_key)
            except KeyError:
                pass


def link_character_to_world(world_id: str, char_id: str) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not cid:
        raise ValueError("char_id required")
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("Cannot link characters into the standalone scope")
    if not world_exists(wid):
        raise FileNotFoundError(wid)

    base = cs.load_library_character(cid)
    if not isinstance(base, dict):
        raise KeyError(f"Character '{cid}' not found in library")

    if str(base.get("type") or "").strip().lower() == "persona":
        raise ValueError("Personas are player shells - link NPC/character cards instead")

    if cid in cs.list_world_character_ids(wid):
        mode = character_link_mode(wid, cid)
        return {
            "status": "already_linked",
            "world_id": wid,
            "char_id": cid,
            "link_mode": mode,
        }

    cs.link_world_stub(wid, cid)
    ensure_standalone_character_key(cid)

    return {
        "status": "linked",
        "world_id": wid,
        "char_id": cid,
        "link_mode": "stub",
    }


def unlink_character(world_id: str, char_id: str) -> bool:
    if not world_id or world_id.strip().lower() == "standalone":
        return False
    return cs.unlink_world(world_id, char_id)


def _character_display_name(world_id: str, char_key: str) -> str:
    card = None
    wid = (world_id or "").strip().lower()
    if wid and wid != STANDALONE_SLUG:
        card = load_character(wid, char_key)
    if not isinstance(card, dict):
        card = cs.load_library_character(char_key)
    if not isinstance(card, dict):
        card = {}
    return str(card.get("name") or char_key).strip() or char_key


def _purge_character_db_and_dirty(world_id: str, *names: str) -> None:
    from engine.memory_store import purge_character_from_db

    seen = set()
    for raw in names:
        name = str(raw or "").strip()
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        try:
            purge_character_from_db(world_id, name)
        except Exception as exc:
            print(f"[studio] character SQLite purge failed for {world_id}/{name}: {exc}")
    try:
        from engine.studio.world_authoring import live_game_session, mark_studio_dirty_if_active

        mark_studio_dirty_if_active(live_game_session() or {}, world_id)
    except Exception:
        pass


def delete_studio_character(
    world_id: str,
    char_key: str,
    resolve: Optional[str] = None,
) -> Dict[str, Any]:
    wid = (world_id or "").strip().lower()
    ck = (char_key or "").strip()
    if not ck:
        raise ValueError("char_key required")

    if not wid or wid == STANDALONE_SLUG:
        if not cs.load_library_character(ck):
            return {"status": "not_found", "scope": "library"}

        links = cs.find_world_links_to_library_char(ck)
        display = _character_display_name(STANDALONE_SLUG, ck)
        if links and not resolve:
            return {
                "status": "needs_resolve",
                "scope": "library",
                "char_key": ck,
                "links": links,
            }

        action = (resolve or "").strip().lower()
        if action == "purge":
            cs.purge_world_links_to_library_char(ck)
            for hit in links:
                _purge_character_db_and_dirty(
                    hit["world_id"], display, hit.get("char_id")
                )
            _purge_character_db_and_dirty(STANDALONE_SLUG, display, ck)
        elif action == "decouple":
            for hit in links:
                cs.decouple_world_entry(hit["world_id"], hit["char_id"])
        elif not links:
            _purge_character_db_and_dirty(STANDALONE_SLUG, display, ck)

        cs.delete_library_character(ck)
        cs.unlink_world(STANDALONE_SLUG, ck)
        remove_existing_portrait_variants(STANDALONE_SLUG, ck)
        return {
            "status": "deleted",
            "scope": "library",
            "char_key": ck,
            "resolve": action or None,
            "links_affected": len(links),
        }

    if not world_exists(wid):
        raise FileNotFoundError(wid)

    display = _character_display_name(wid, ck)
    ok = unlink_character(wid, ck)
    if ok:
        _purge_character_db_and_dirty(wid, display, ck)
        remove_existing_portrait_variants(wid, ck)
        return {"status": "removed_from_world", "world_id": wid, "char_key": ck}
    return {"status": "not_found", "world_id": wid, "char_key": ck}


def provision_persona_world_instance(world_id: str, persona_id: str) -> Dict[str, Any]:
    """Ensure a world-local persona instance exists (linked patch with mechanics)."""
    from engine.player_instance import build_persona_instance_patch

    wid = (world_id or "").strip().lower()
    pid = (persona_id or "").strip()
    if not pid:
        raise ValueError("persona_id required")
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("Persona instances require a campaign world")
    if not world_exists(wid):
        raise FileNotFoundError(wid)

    persona = cs.load_library_character(pid)
    if not isinstance(persona, dict) or str(persona.get("type") or "").strip().lower() != "persona":
        raise ValueError(f"'{pid}' is not a persona")

    # A world may hold any number of persona instances. A persona is just a
    # character the player controls, and separate chats in the same world can
    # each pick a different one.
    entry = cs.load_world_entry(wid, pid)
    existing_patch: Dict[str, Any] = {}
    if isinstance(entry, dict):
        raw_patch = entry.get("_patch")
        if isinstance(raw_patch, dict):
            existing_patch = dict(raw_patch)

    patch_body = build_persona_instance_patch(
        wid,
        existing_patch,
        fill_missing_only=bool(existing_patch),
    )
    status = "exists" if entry is not None else "provisioned"
    cs.save_world_patch(wid, pid, pid, patch_body)

    merged = load_character(wid, pid)
    return {
        "status": status,
        "world_id": wid,
        "char_id": pid,
        "link_mode": character_link_mode(wid, pid),
        "patch_applied": patch_body,
        "character": merged if isinstance(merged, dict) else {},
    }


def promote_world_character_to_library(
    world_id: str,
    char_key: str,
    new_char_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Serialize merged world character state into a new global library card."""
    wid = (world_id or "").strip().lower()
    ck = (char_key or "").strip()
    if not ck:
        raise ValueError("char_key required")
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("Promote requires a world-scoped character")
    if not world_exists(wid):
        raise FileNotFoundError(wid)

    merged = load_character(wid, ck)
    if not isinstance(merged, dict):
        raise FileNotFoundError(f"Character '{ck}' not found in world '{wid}'")

    slug = (new_char_id or f"{ck}_{wid}_matured").strip()
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", slug).strip("_").lower()
    if not slug:
        raise ValueError("invalid promoted char id")

    base_slug = slug
    n = 2
    while cs.load_library_character(slug):
        slug = f"{base_slug}_{n}"
        n += 1

    promoted = copy.deepcopy(merged)
    promoted.pop("_link", None)
    promoted.pop("_patch", None)
    promoted.pop("is_override", None)
    if str(promoted.get("type") or "").strip().lower() == "persona":
        promoted["type"] = "character"

    cs.save_library_character(slug, promoted)
    ensure_standalone_character_key(slug)

    src_port = find_portrait_path(wid, ck)
    if src_port:
        dst = library_portraits_dir() / f"{slug}{src_port.suffix.lower()}"
        if not dst.is_file():
            try:
                shutil.copy2(str(src_port), str(dst))
            except Exception:
                pass

    return {
        "status": "promoted",
        "char_id": slug,
        "source_world": wid,
        "source_char": ck,
        "name": promoted.get("name") or slug,
    }
