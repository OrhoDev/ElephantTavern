"""
Disk + session helpers for ElephanTavern Studio API.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from engine.authoring import WORLDS_DIR, list_world_ids, merge_character_into_file
    from engine.state_manager import StateManager
except ImportError:
    from authoring import WORLDS_DIR, list_world_ids, merge_character_into_file  # type: ignore
    from state_manager import StateManager  # type: ignore

STANDALONE_SLUG = "standalone"
PORTRAIT_EXT_RE = re.compile(r"\.(png|jpg|jpeg|webp)$", re.I)
TRACK_AUDIO_EXT = {".mp3", ".wav", ".ogg", ".flac"}
TRACK_NAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def library_characters_path() -> Path:
    p = WORLDS_DIR.parent / "library" / "characters.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}", encoding="utf-8")
    return p


def library_portraits_dir() -> Path:
    d = WORLDS_DIR.parent / "library" / "portraits"
    d.mkdir(parents=True, exist_ok=True)
    return d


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


def ensure_standalone_world() -> None:
    d = WORLDS_DIR / STANDALONE_SLUG
    d.mkdir(parents=True, exist_ok=True)
    ch = d / "characters.json"
    if not ch.exists():
        ch.write_text("{}", encoding="utf-8")
    cfg = d / "config.json"
    if not cfg.exists():
        minimal = {
            "world_name": "Standalone",
            "system_directive": "Standalone characters not bound to a specific world.",
            "narrator_style": "Clear, adaptable narrator.",
            "mechanics": False,
            "lore": False,
            "forbidden_words": [],
            "terminology": {"magic_system": "Abilities", "ultimate_move": "Ultimate"},
            "system_math": {
                "health_stat": "HP",
                "energy_stat": "Energy",
                "base_max_health": 100,
                "base_max_energy": 100,
                "ability_tiers": [],
                "trait_overrides": {},
            },
        }
        cfg.write_text(json.dumps(minimal, indent=2, ensure_ascii=False), encoding="utf-8")
    for name in ("world.json", "techniques.json", "examples.json"):
        p = d / name
        if not p.exists():
            if name == "world.json":
                p.write_text('{"setting": "Standalone mode."}', encoding="utf-8")
            elif name == "techniques.json":
                p.write_text("{}", encoding="utf-8")
            else:
                p.write_text("{}", encoding="utf-8")


def world_exists(world_id: str) -> bool:
    wid = (world_id or "").strip().lower()
    if not wid:
        return False
    return (WORLDS_DIR / wid).is_dir() and (WORLDS_DIR / wid / "config.json").is_file()


def mark_studio_dirty_if_active(game_session: Dict[str, Any], world_id: str) -> None:
    ctx = game_session.get("context")
    if not ctx:
        return
    sm = ctx.get("state_manager")
    if sm is None or not hasattr(sm, "world_name"):
        return
    if str(getattr(sm, "world_name", "")).strip().lower() == str(world_id).strip().lower():
        game_session["studio_dirty"] = True


def reload_game_session_state_from_disk(game_session: Dict[str, Any]) -> None:
    ctx = game_session.get("context")
    if not ctx:
        game_session.pop("studio_dirty", None)
        return
    sm = ctx.get("state_manager")
    if sm is None or not hasattr(sm, "world_name"):
        game_session.pop("studio_dirty", None)
        return
    w = str(getattr(sm, "world_name", "") or "").strip()
    if not w:
        game_session.pop("studio_dirty", None)
        return
    new_sm = StateManager(world_name=w, enable_retriever=True)
    ctx["state_manager"] = new_sm
    game_session.pop("studio_dirty", None)


def load_config(world_id: str) -> Dict[str, Any]:
    p = WORLDS_DIR / world_id / "config.json"
    if not p.is_file():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(world_id: str, config: Dict[str, Any]) -> None:
    p = WORLDS_DIR / world_id / "config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def portrait_dir(world_id: str) -> Path:
    d = WORLDS_DIR / world_id / "portraits"
    d.mkdir(parents=True, exist_ok=True)
    return d


def world_tracks_dir(world_id: str) -> Path:
    d = WORLDS_DIR / world_id / "tracks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def world_cover_dir(world_id: str) -> Path:
    d = WORLDS_DIR / world_id / "cover"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_world_track_files(world_id: str) -> List[str]:
    td = world_tracks_dir(world_id)
    if not td.is_dir():
        return []
    out: List[str] = []
    for p in sorted(td.iterdir()):
        if not p.is_file():
            continue
        if p.name.lower() == "metadata.json":
            continue
        if p.suffix.lower() in TRACK_AUDIO_EXT:
            out.append(p.name)
    return out


def load_music_metadata_file(world_id: str) -> Dict[str, Any]:
    p = world_tracks_dir(world_id) / "metadata.json"
    if not p.is_file():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_music_metadata_file(world_id: str, meta: Dict[str, Any]) -> None:
    p = world_tracks_dir(world_id) / "metadata.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)


def sanitize_track_filename(raw_name: str) -> tuple[str, str]:
    """Return (safe_basename_with_ext, error_or_empty)."""
    name = (raw_name or "track").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name in (".", ".."):
        return "", "invalid filename"
    if "\x00" in name:
        return "", "invalid filename"
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    if ext not in TRACK_AUDIO_EXT:
        return "", f"allowed types: {', '.join(sorted(TRACK_AUDIO_EXT))}"
    stem_clean = TRACK_NAME_SAFE_RE.sub("_", stem).strip("._-")
    if not stem_clean:
        stem_clean = "track"
    safe = f"{stem_clean}{ext}"
    return safe, ""


def write_world_track_file(world_id: str, safe_filename: str, data: bytes) -> Path:
    td = world_tracks_dir(world_id)
    dest = (td / safe_filename).resolve()
    if not str(dest).startswith(str(td.resolve())):
        raise ValueError("path escape")
    with open(dest, "wb") as out:
        out.write(data)
    return dest


def delete_world_track_file(world_id: str, filename: str) -> bool:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name.lower() == "metadata.json":
        return False
    allowed = set(list_world_track_files(world_id))
    if name not in allowed:
        return False
    td = world_tracks_dir(world_id)
    p = (td / name).resolve()
    if not str(p).startswith(str(td.resolve())) or not p.is_file():
        return False
    try:
        p.unlink()
    except OSError:
        return False
    meta = load_music_metadata_file(world_id)
    if name in meta:
        del meta[name]
        save_music_metadata_file(world_id, meta)
    return True


def set_track_mood_tags(world_id: str, filename: str, tags: List[str]) -> None:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name.lower() == "metadata.json":
        raise ValueError("invalid filename")
    allowed = set(list_world_track_files(world_id))
    if name not in allowed:
        raise FileNotFoundError(name)
    meta = load_music_metadata_file(world_id)
    cleaned = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
    if cleaned:
        meta[name] = cleaned
    else:
        meta.pop(name, None)
    save_music_metadata_file(world_id, meta)


def find_portrait_path(world_id: str, char_id: str) -> Optional[Path]:
    # 1. Check world override
    base = WORLDS_DIR / world_id / "portraits"
    cid = (char_id or "").strip()
    if base.is_dir():
        for p in base.iterdir():
            if p.is_file() and p.stem.lower() == cid.lower():
                return p
    # 2. Check global library
    lib_base = library_portraits_dir()
    if lib_base.is_dir():
        for p in lib_base.iterdir():
            if p.is_file() and p.stem.lower() == cid.lower():
                return p
    return None


def find_world_cover_path(world_id: str) -> Optional[Path]:
    base = WORLDS_DIR / world_id / "cover"
    if not base.is_dir():
        return None
    for p in base.iterdir():
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            return p
    return None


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
        rows.append(
            {
                "char_id": str(char_key),
                "name": name,
                "type": str(cdata.get("type") or "character"),
                "world_id": "standalone", # Global items don't have a strict world_id
                "portrait_url": pu,
                "last_modified": mtime,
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

def studio_world_payload(world_id: str) -> Dict[str, Any]:
    wdir = WORLDS_DIR / world_id
    if not wdir.is_dir():
        raise FileNotFoundError(world_id)
    cfg = load_config(world_id)

    # Resolve techniques from global library
    technique_ids = cfg.get("techniques")
    tech: Dict[str, Any] = {}
    if isinstance(technique_ids, list):
        # New style: resolve from library
        lib_path = Path(__file__).parent.parent / "library" / "techniques.json"
        all_lib: Dict[str, Any] = {}
        if lib_path.is_file():
            try:
                with open(lib_path, "r", encoding="utf-8") as f:
                    all_lib = json.load(f)
            except Exception:
                all_lib = {}
        for tid in technique_ids:
            entry = all_lib.get(tid)
            if isinstance(entry, dict):
                tech[tid] = entry
    else:
        # Legacy: read world-scoped file
        tech_path = wdir / "techniques.json"
        if tech_path.is_file():
            try:
                with open(tech_path, "r", encoding="utf-8") as f:
                    tech = json.load(f)
            except Exception:
                tech = {}

    world_path = wdir / "world.json"
    wr: Dict[str, Any] = {}
    if world_path.is_file():
        try:
            with open(world_path, "r", encoding="utf-8") as f:
                wr = json.load(f)
        except Exception:
            wr = {}
    ch_path = wdir / "characters.json"
    char_keys: List[str] = []
    if ch_path.is_file():
        try:
            with open(ch_path, "r", encoding="utf-8") as f:
                ch = json.load(f)
            if isinstance(ch, dict):
                char_keys = sorted(ch.keys())
        except Exception:
            pass
    track_files = list_world_track_files(world_id)
    music_meta = load_music_metadata_file(world_id)
    cover_p = find_world_cover_path(world_id)

    # Resolve track IDs from config
    track_ids = cfg.get("tracks")

    return {
        "world_id": world_id,
        "config": cfg,
        "techniques": tech if isinstance(tech, dict) else {},
        "technique_ids": list(technique_ids) if isinstance(technique_ids, list) else [],
        "track_ids": list(track_ids) if isinstance(track_ids, list) else [],
        "world_rules": wr if isinstance(wr, dict) else {},
        "characters": char_keys,
        "tracks": track_files,
        "music_metadata": music_meta if isinstance(music_meta, dict) else {},
        "cover_image": f"/api/studio/world/cover?world_id={world_id}" if cover_p else "",
    }


def write_techniques_file(world_id: str, techniques: Dict[str, Any]) -> None:
    p = WORLDS_DIR / world_id / "techniques.json"
    if not p.parent.is_dir():
        raise FileNotFoundError(world_id)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(techniques, f, indent=2, ensure_ascii=False)


def merge_world_lore_chunks(world_id: str, lore_chunks: List[str], display_name: Optional[str] = None) -> None:
    path = WORLDS_DIR / world_id / "world.json"
    data: Dict[str, Any] = {}
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    sections = data.get("sections")
    if not isinstance(sections, dict):
        sections = {}
    for i, chunk in enumerate(lore_chunks or []):
        if str(chunk).strip():
            sections[f"chunk_{i}"] = str(chunk).strip()
    data["sections"] = sections
    if display_name and "world_name" not in data:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
