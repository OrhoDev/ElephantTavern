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


def find_portrait_path(world_id: str, char_id: str) -> Optional[Path]:
    base = WORLDS_DIR / world_id / "portraits"
    if not base.is_dir():
        return None
    cid = (char_id or "").strip()
    for p in base.iterdir():
        if not p.is_file():
            continue
        stem = p.stem.lower()
        if stem == cid.lower():
            return p
    return None


def list_studio_characters() -> List[Dict[str, Any]]:
    ensure_standalone_world()
    rows: List[Dict[str, Any]] = []
    for wid in list_world_ids():
        path = WORLDS_DIR / wid / "characters.json"
        if not path.is_file():
            continue
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime).isoformat()
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for char_key, cdata in data.items():
            if not isinstance(cdata, dict):
                continue
            name = (cdata.get("name") or char_key or "?").strip()
            pu = f"/api/studio/portrait?world_id={wid}&char_id={char_key}"
            rows.append(
                {
                    "char_id": str(char_key),
                    "name": name,
                    "type": str(cdata.get("type") or "character"),
                    "world_id": wid,
                    "portrait_url": pu,
                    "last_modified": mtime,
                }
            )
    rows.sort(key=lambda r: r.get("last_modified") or "", reverse=True)
    return rows


def list_personas() -> List[Dict[str, Any]]:
    """All characters explicitly marked as type=persona across worlds."""
    ensure_standalone_world()
    out: List[Dict[str, Any]] = []
    for wid in list_world_ids():
        path = WORLDS_DIR / wid / "characters.json"
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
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
                    "world_id": wid,
                    "portrait_url": f"/api/studio/portrait?world_id={wid}&char_id={char_key}",
                    "background": str(cdata.get("background") or "").strip(),
                }
            )
    out.sort(key=lambda r: (r.get("name") or "").lower())
    return out


def find_persona_by_id(persona_id: str) -> Optional[Dict[str, Any]]:
    """Locate a persona by char_id across all worlds."""
    pid = (persona_id or "").strip()
    if not pid:
        return None
    for p in list_personas():
        if str(p.get("char_id") or "").strip() == pid:
            world_id = str(p.get("world_id") or "").strip().lower()
            char_id = str(p.get("char_id") or "").strip()
            if not world_id or not char_id:
                continue
            c = load_character(world_id, char_id)
            if isinstance(c, dict):
                return {"world_id": world_id, "char_id": char_id, "character": c}
    return None


def load_character(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    path = WORLDS_DIR / world_id / "characters.json"
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        c = data.get(char_id)
        return c if isinstance(c, dict) else None
    except Exception:
        return None


def save_studio_character(world_id: str, char_key: str, character: Dict[str, Any]) -> None:
    path = WORLDS_DIR / world_id / "characters.json"
    if not path.parent.is_dir():
        raise FileNotFoundError(world_id)
    data: Dict[str, Any] = {}
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    prev = data.get(char_key) if isinstance(data.get(char_key), dict) else {}
    merged = {**prev, **character}
    ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
    ns = character.get("state") if isinstance(character.get("state"), dict) else {}
    if ps or ns:
        merged["state"] = {**ps, **ns}
    data[char_key] = merged
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def studio_world_payload(world_id: str) -> Dict[str, Any]:
    wdir = WORLDS_DIR / world_id
    if not wdir.is_dir():
        raise FileNotFoundError(world_id)
    cfg = load_config(world_id)
    tech_path = wdir / "techniques.json"
    tech: Dict[str, Any] = {}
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
    return {
        "world_id": world_id,
        "config": cfg,
        "techniques": tech if isinstance(tech, dict) else {},
        "world_rules": wr if isinstance(wr, dict) else {},
        "characters": char_keys,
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
