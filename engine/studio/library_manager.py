import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime
from engine.authoring import WORLDS_DIR, list_world_ids
from engine.studio.media_manager import find_portrait_path, remove_existing_portrait_variants, library_portraits_dir
from engine.studio.world_authoring import ensure_standalone_world, world_exists
STANDALONE_SLUG = "standalone"


def library_characters_path() -> Path:
    p = WORLDS_DIR.parent / "library" / "characters.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}", encoding="utf-8")
    return p

def migrate_characters_to_library() -> None:
    lib_path = library_characters_path()
    try:
        with open(lib_path, "r", encoding="utf-8") as f:
            lib_chars = json.load(f)
    except Exception:
        lib_chars = {}
        
    changed_lib = False
    
    for wid in list_world_ids():
        p = WORLDS_DIR / wid / "characters.json"
        if not p.is_file():
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                world_chars = json.load(f)
        except Exception:
            continue
            
        changed_world = False
        new_world_chars = {}
        
        for cid, cdata in world_chars.items():
            if not isinstance(cdata, dict):
                continue
                
            if not cdata or cdata.get("is_override"):
                new_world_chars[cid] = cdata
                continue
                
            base_cid = cid
            if base_cid in lib_chars:
                base_cid = f"{cid}_{wid}"
            
            cdata.pop("is_override", None)
            lib_chars[base_cid] = cdata
            changed_lib = True
            
            new_world_chars[base_cid] = {}
            changed_world = True
            
            # Move portrait
            old_port = find_portrait_path(wid, cid)
            if old_port:
                new_port = library_portraits_dir() / f"{base_cid}{old_port.suffix}"
                import shutil
                try:
                    shutil.move(str(old_port), str(new_port))
                except Exception:
                    pass
                    
        if changed_world:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(new_world_chars, f, indent=2, ensure_ascii=False)
                
    if changed_lib:
        with open(lib_path, "w", encoding="utf-8") as f:
            json.dump(lib_chars, f, indent=2, ensure_ascii=False)

def _load_world_characters_map(world_id: str) -> Dict[str, Any]:
    path = WORLDS_DIR / world_id / "characters.json"
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def worlds_linked_to_character(char_id: str) -> List[str]:
    """World slugs (excluding standalone) that reference this library char_id."""
    cid = (char_id or "").strip()
    if not cid:
        return []
    linked: List[str] = []
    for wid in list_world_ids():
        if wid == STANDALONE_SLUG:
            continue
        world_chars = _load_world_characters_map(wid)
        if cid in world_chars:
            linked.append(wid)
    return sorted(linked)


def character_link_mode(world_id: str, char_id: str) -> str:
    """
    How a character is stored for a world scope:
    - missing: not linked in this world
    - stub: linked library entry (empty {} in world file)
    - override: world-specific fork (is_override=true)
    - legacy: full record in world file without override flag (pre-library migration)
    """
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not wid or not cid:
        return "missing"
    if wid == STANDALONE_SLUG:
        lib = _load_library_characters_map()
        return "library" if cid in lib else "missing"
    entry = _load_world_characters_map(wid).get(cid)
    if entry is None:
        return "missing"
    if not isinstance(entry, dict) or not entry:
        return "stub"
    if entry.get("is_override"):
        return "override"
    return "legacy"


def _load_library_characters_map() -> Dict[str, Any]:
    lib_path = library_characters_path()
    if not lib_path.is_file():
        return {}
    try:
        with open(lib_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def list_studio_characters() -> List[Dict[str, Any]]:
    ensure_standalone_world()
    rows: List[Dict[str, Any]] = []

    lib_path = library_characters_path()
    try:
        mtime = datetime.fromtimestamp(lib_path.stat().st_mtime).isoformat()
        with open(lib_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
        mtime = ""

    if not isinstance(data, dict):
        return []

    for char_key, cdata in data.items():
        if not isinstance(cdata, dict):
            continue
        name = (cdata.get("name") or char_key or "?").strip()
        pu = f"/api/studio/portrait?char_id={char_key}"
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
    """All characters explicitly marked as type=persona in the global library."""
    ensure_standalone_world()
    out: List[Dict[str, Any]] = []
    
    lib_path = library_characters_path()
    try:
        with open(lib_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
        
    if not isinstance(data, dict):
        return []
        
    for char_key, cdata in data.items():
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
                "portrait_url": f"/api/studio/portrait?char_id={char_key}",
                "background": str(cdata.get("background") or "").strip(),
            }
        )
    out.sort(key=lambda r: (r.get("name") or "").lower())
    return out

def find_persona_by_id(persona_id: str) -> Optional[Dict[str, Any]]:
    """Locate a persona by char_id from the global library."""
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
    """Ensure worlds/standalone/characters.json contains this key (stub entry)."""
    ensure_standalone_world()
    key = (char_key or "").strip()
    if not key:
        return
    path = WORLDS_DIR / STANDALONE_SLUG / "characters.json"
    data: Dict[str, Any] = {}
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                data = raw
        except Exception:
            data = {}
    if key not in data:
        data[key] = {}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

def ensure_standalone_chat_clone(source_world_id: str, char_id: str) -> Dict[str, str]:
    """
    Create/get isolated standalone clone for character-chat mode.
    Returns {"char_id": <clone_id>, "world_id": "standalone"}.
    """
    src_w = (source_world_id or "").strip().lower()
    src_id = (char_id or "").strip()
    if not src_id:
        raise ValueError("char_id required")
    if not src_w:
        src_w = STANDALONE_SLUG

    # If already standalone-scoped, use as-is.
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
    base_char = None
    lib_path = library_characters_path()
    if lib_path.is_file():
        try:
            with open(lib_path, "r", encoding="utf-8") as f:
                lib_data = json.load(f)
            base_char = lib_data.get(char_id)
        except Exception:
            pass

    override_char = None
    if world_id and world_id.lower() != "standalone":
        path = WORLDS_DIR / world_id / "characters.json"
        if path.is_file():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                override = data.get(char_id)
                if isinstance(override, dict) and override.get("is_override"):
                    override_char = override
            except Exception:
                pass
                
    if override_char:
        return override_char
    if isinstance(base_char, dict):
        return base_char
    return None

def save_studio_character(world_id: str, char_key: str, character: Dict[str, Any], is_override: bool = False) -> None:
    is_standalone = not world_id or world_id.strip().lower() == "standalone"
    if not is_override or is_standalone:
        lib_path = library_characters_path()
        data = {}
        if lib_path.is_file():
            try:
                with open(lib_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
        
        prev = data.get(char_key) if isinstance(data.get(char_key), dict) else {}
        merged = {**prev, **character}
        ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
        ns = character.get("state") if isinstance(character.get("state"), dict) else {}
        if ps or ns:
            merged["state"] = {**ps, **ns}
        data[char_key] = merged
        
        with open(lib_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            
    if not is_standalone:
        path = WORLDS_DIR / world_id / "characters.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if path.is_file():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
                
        if is_override:
            prev = data.get(char_key) if isinstance(data.get(char_key), dict) else {}
            merged = {**prev, **character}
            merged["is_override"] = True
            ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
            ns = character.get("state") if isinstance(character.get("state"), dict) else {}
            if ps or ns:
                merged["state"] = {**ps, **ns}
            data[char_key] = merged
        else:
            if char_key not in data:
                data[char_key] = {}
                
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

def link_character_to_world(world_id: str, char_id: str) -> Dict[str, Any]:
    """
    Link a canonical library character into a world via an empty stub entry.

    The library record is unchanged. World-specific edits later use is_override=true.
    """
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not cid:
        raise ValueError("char_id required")
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("Cannot link characters into the standalone scope")
    if not world_exists(wid):
        raise FileNotFoundError(wid)

    lib_data = _load_library_characters_map()
    base = lib_data.get(cid)
    if not isinstance(base, dict):
        raise KeyError(f"Character '{cid}' not found in library")

    if str(base.get("type") or "").strip().lower() == "persona":
        raise ValueError("Personas are player shells — link NPC/character cards instead")

    path = WORLDS_DIR / wid / "characters.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    world_chars = _load_world_characters_map(wid)

    if cid in world_chars:
        mode = character_link_mode(wid, cid)
        return {
            "status": "already_linked",
            "world_id": wid,
            "char_id": cid,
            "link_mode": mode,
        }

    world_chars[cid] = {}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(world_chars, f, indent=2, ensure_ascii=False)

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
    path = WORLDS_DIR / world_id / "characters.json"
    if not path.is_file():
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
        
    if char_id in data:
        del data[char_id]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    return False


def delete_studio_character(world_id: str, char_key: str) -> Dict[str, Any]:
    """
    Remove a character from disk.

    - standalone (or empty): delete canonical entry from library/characters.json,
      drop stub from worlds/standalone/characters.json, remove portraits.
    - other worlds: remove char_key from that world's characters.json only (unlink);
      canonical library data is unchanged.
    """
    wid = (world_id or "").strip().lower()
    ck = (char_key or "").strip()
    if not ck:
        raise ValueError("char_key required")

    if not wid or wid == STANDALONE_SLUG:
        lib_path = library_characters_path()
        data: Dict[str, Any] = {}
        if lib_path.is_file():
            try:
                with open(lib_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data = raw
            except Exception:
                data = {}
        if ck not in data:
            return {"status": "not_found", "scope": "library"}

        del data[ck]
        with open(lib_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

        st_path = WORLDS_DIR / STANDALONE_SLUG / "characters.json"
        if st_path.is_file():
            try:
                with open(st_path, "r", encoding="utf-8") as f:
                    st = json.load(f)
                if isinstance(st, dict) and ck in st:
                    del st[ck]
                    with open(st_path, "w", encoding="utf-8") as f:
                        json.dump(st, f, indent=2, ensure_ascii=False)
            except Exception:
                pass

        remove_existing_portrait_variants(STANDALONE_SLUG, ck)
        return {"status": "deleted", "scope": "library", "char_key": ck}

    if not world_exists(wid):
        raise FileNotFoundError(wid)

    ok = unlink_character(wid, ck)
    if ok:
        remove_existing_portrait_variants(wid, ck)
        return {"status": "removed_from_world", "world_id": wid, "char_key": ck}
    return {"status": "not_found", "world_id": wid, "char_key": ck}