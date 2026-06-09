import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from engine.authoring import WORLDS_DIR
from engine.state_manager import StateManager
from engine.studio.media_manager import list_world_track_files, load_music_metadata_file, find_world_cover_path
STANDALONE_SLUG = "standalone"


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
    for name in ("world.json", "techniques.json", "items.json", "examples.json"):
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


def delete_world_folder(world_id: str) -> None:
    """Remove worlds/<slug>/ entirely. Refuses standalone."""
    wid = (world_id or "").strip().lower()
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("cannot delete standalone world")
    if not world_exists(wid):
        raise FileNotFoundError(wid)
    shutil.rmtree(WORLDS_DIR / wid)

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

def studio_world_payload(world_id: str) -> Dict[str, Any]:
    wdir = WORLDS_DIR / world_id
    if not wdir.is_dir():
        raise FileNotFoundError(world_id)
    cfg = load_config(world_id)

    from engine.catalog_resolve import resolve_items_catalog, resolve_techniques_catalog

    tech = resolve_techniques_catalog(world_id)
    items = resolve_items_catalog(world_id)
    technique_ids = cfg.get("techniques")
    item_ids = cfg.get("items")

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
        "items": items if isinstance(items, dict) else {},
        "item_ids": list(item_ids) if isinstance(item_ids, list) else [],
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


def write_items_file(world_id: str, items: Dict[str, Any]) -> None:
    p = WORLDS_DIR / world_id / "items.json"
    if not p.parent.is_dir():
        raise FileNotFoundError(world_id)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)

def merge_world_lore_chunks(
    world_id: str,
    lore_chunks: List[str],
    display_name: Optional[str] = None,
    intro_message: Optional[str] = None,
) -> None:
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
    # Keep intro message as top-level world key so runtime can inject it at chat start.
    if intro_message is not None:
        data["intro_message"] = str(intro_message).strip()
    if display_name and "world_name" not in data:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    # Refresh the NCE canon index so the next StateManager load sees the new
    # lore chunks without waiting for a stale-mtime check.
    try:
        from engine.card_ingestor import _recompile_nce_index

        _recompile_nce_index(world_id)
    except Exception:
        pass