"""
Aggregated data for the Home / Library UI: worlds, personas, resume snapshot.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import character_storage as cs
from engine.authoring import WORLDS_DIR, list_world_ids
from engine.context import list_sessions, load_session
from engine.session_store import coerce_session_world_slug
from engine.studio.media_manager import resolve_play_portrait_url, world_cover_api_url
from engine.character_scenarios import normalize_starting_scenarios
from engine.studio.library_manager import load_character


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _count_lore_entries(world_dir: Path) -> int:
    n = 0
    wj = world_dir / "world.json"
    data = _load_json(wj)
    if isinstance(data, dict):
        for _k, v in data.items():
            if isinstance(v, str) and v.strip():
                n += 1
            elif isinstance(v, (list, dict)) and v:
                n += 1
    lb = world_dir / "lorebooks"
    if lb.is_dir():
        for p in lb.glob("*.json"):
            obj = _load_json(p)
            if not isinstance(obj, dict):
                continue
            ent = obj.get("entries")
            if isinstance(ent, list):
                n += len([e for e in ent if isinstance(e, dict) and (e.get("content") or "").strip()])
    return n


def _infer_persona_badge(char: Dict[str, Any], char_key: str) -> str:
    if str(char.get("type") or "").strip().lower() == "persona":
        return "Persona"
    tags = [str(t).lower() for t in (char.get("tags") or [])]
    if "protagonist" in tags:
        return "Protagonist"
    if char_key.lower() in ("protagonist", "player", "user", "hero"):
        return "Protagonist"
    blob = (
        f"{char.get('species', '')} {char.get('appearance', '')} "
        f"{char.get('personality', '')} {' '.join(tags)}"
    ).lower()
    for tok in ("spirit", "curse", "beast", "dragon", "demon", "monster", "entity"):
        if tok in blob:
            return "Creature"
    return "NPC"


def _resume_readout_from_session(data: Dict[str, Any]) -> Dict[str, str]:
    meta = data.get("metadata") or {}
    ctx = data.get("context") or {}
    chrono = ctx.get("chrono") or {}
    day = chrono.get("day", 1)
    scene = (ctx.get("scene") or meta.get("scene") or "-") or "-"
    uc = (ctx.get("user_character") or meta.get("user_character") or "").strip()
    hp_line = "-"
    for c in ctx.get("characters") or []:
        if not isinstance(c, dict):
            continue
        nm = (c.get("name") or "").strip().lower()
        if uc and nm != uc.lower() and uc.lower() not in nm and nm not in uc.lower():
            continue
        st = c.get("state") or {}
        stats = st.get("stats") or {}
        hp = stats.get("hp")
        mhp = stats.get("max_hp")
        if hp is not None and mhp is not None:
            hp_line = f"{hp}/{mhp}"
            break
        if hp is not None:
            hp_line = str(hp)
            break
    turn_c = ctx.get("turn_count")
    if turn_c is None:
        turn_c = meta.get("turn_count", 0)
    return {
        "DAY_COUNT": str(day),
        "CURRENT_LOCATION": str(scene)[:120],
        "VITALS_HP": hp_line,
        "TURN_COUNT": str(int(turn_c or 0)),
    }


def build_home_resume_snapshot() -> Optional[Dict[str, Any]]:
    sessions = list_sessions()
    if not sessions:
        return None
    top = sessions[0]
    sid = top.get("session_id")
    if not sid:
        return None
    data = load_session(sid)
    title = (top.get("label") or top.get("scene") or "Untitled run").strip() or "Untitled run"
    from engine.demo_session import session_is_demo

    if not data:
        tc = int(top.get("turn_log_count") or 0)
        return {
            "session_id": sid,
            "title": title,
            "world": coerce_session_world_slug(top.get("world") or "", session_id=sid),
            "scene": str(top.get("scene") or "").strip(),
            "user_character": top.get("user_character") or "",
            "user_character_label": str(top.get("user_character_label") or "").strip(),
            "updated_at": top.get("updated_at") or top.get("created_at") or "",
            "turn_count": tc,
            "readout": {
                "DAY_COUNT": "-",
                "CURRENT_LOCATION": "-",
                "VITALS_HP": "-",
                "TURN_COUNT": str(tc),
            },
            "demo": session_is_demo(top, sid),
        }
    meta = data.get("metadata") or {}
    readout = _resume_readout_from_session(data)
    ctx = data.get("context") or {}
    if not isinstance(ctx, dict):
        ctx = {}
    wslug = coerce_session_world_slug(
        meta.get("world") or top.get("world"),
        context=ctx,
        session_id=sid,
    )
    try:
        tc = int(readout.get("TURN_COUNT") or 0)
    except (TypeError, ValueError):
        tc = 0
    scene = str(
        ctx.get("scene") or meta.get("scene") or top.get("scene") or ""
    ).strip()
    player_label = str(
        ctx.get("user_character_label")
        or meta.get("user_character_label")
        or top.get("user_character_label")
        or ""
    ).strip()
    out = {
        "session_id": sid,
        "title": (meta.get("label") or meta.get("scene") or title)[:200],
        "world": wslug,
        "scene": scene,
        "user_character": meta.get("user_character") or top.get("user_character") or "",
        "user_character_label": player_label,
        "updated_at": meta.get("updated_at") or top.get("updated_at") or "",
        "turn_count": tc,
        "readout": readout,
        "demo": session_is_demo(meta, sid),
    }
    for key in (
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "sandbox_world_id",
        "source_world_id",
    ):
        val = ctx.get(key) or meta.get(key)
        if val:
            out[key] = val
    return out


def _library_key_already_listed(char_key: str, listed_keys: set[str]) -> bool:
    """True when a library id is already represented by a world roster slug."""
    ck = str(char_key or "").strip().lower()
    if not ck:
        return True
    if ck in listed_keys:
        return True
    for k in listed_keys:
        if k == ck or k.startswith(f"{ck}_") or ck.startswith(f"{k}_"):
            return True
    return False


def _append_library_only_personas(
    personas_out: List[Dict[str, Any]],
    *,
    link_index: Optional[Dict[str, List[str]]] = None,
) -> None:
    """
    Surface global library characters on Home in the Library shelf.

    World roster entries stay under their world; any character with a
    library/characters/<id>.json file also gets a standalone row so the
    global library section lists them too.
    """
    standalone_keys = {
        str(p.get("char_key") or "").strip().lower()
        for p in personas_out
        if str(p.get("world_id") or "").strip().lower() == cs.STANDALONE_SLUG
    }
    for char_key in cs.list_library_character_ids():
        ck = str(char_key).strip()
        if not ck or ck.lower() in standalone_keys:
            continue
        cdata = cs.load_library_character(ck)
        if not isinstance(cdata, dict):
            continue
        name = (cdata.get("name") or ck or "?").strip()
        port_url = resolve_play_portrait_url(cdata.get("portrait"), "standalone", ck) or ""
        char_type = str(cdata.get("type") or "character").strip().lower()
        linked_worlds = cs.worlds_linked_to_character(ck, index=link_index)
        personas_out.append(
            {
                "world_id": "standalone",
                "char_key": ck,
                "name": name,
                "type": char_type,
                "type_badge": _infer_persona_badge(cdata, ck),
                "portrait": port_url,
                "linked_worlds": linked_worlds,
                "starting_scenarios": normalize_starting_scenarios(cdata),
            }
        )
        standalone_keys.add(ck.lower())


def build_home_catalog() -> Dict[str, Any]:
    from engine.player_instance import is_persona_instance_entry
    from engine.studio.world_authoring import load_locations, load_scenarios

    worlds_out: List[Dict[str, Any]] = []
    personas_out: List[Dict[str, Any]] = []
    # One pass over world character files; reused for every persona row below.
    link_index = cs.build_worlds_linked_index()

    for wid in list_world_ids():
        wdir = WORLDS_DIR / wid
        cfg = _load_json(wdir / "config.json") or {}
        display = (cfg.get("world_name") or wid.replace("-", " ").title()).strip()

        techs = _load_json(wdir / "techniques.json")
        tech_n = len(techs) if isinstance(techs, dict) else 0

        char_ids = [
            cid
            for cid in cs.list_world_character_ids(wid)
            if not is_persona_instance_entry(wid, cid)
        ]
        char_n = len(char_ids)

        lore_n = _count_lore_entries(wdir)

        cover_url = world_cover_api_url(wid)
        demo_persona_id = str(cfg.get("demo_persona_id") or "").strip().lower()
        intro_message = ""
        default_scene = ""
        wjson = _load_json(wdir / "world.json") or {}
        if isinstance(wjson, dict):
            intro_message = str(wjson.get("intro_message") or "").strip()
        default_scene = str(cfg.get("default_scene") or wjson.get("default_scene") or "").strip()

        location_rows = [
            {
                "name": str(row.get("name") or "").strip(),
                "parent": str(row.get("parent") or "").strip(),
                "description": str(row.get("description") or "").strip(),
            }
            for row in load_locations(wid)
            if str(row.get("name") or "").strip()
        ]
        scenario_rows = load_scenarios(wid)

        worlds_out.append(
            {
                "id": wid,
                "display_name": display,
                "technique_count": tech_n,
                "lore_entry_count": lore_n,
                "entity_count": char_n,
                "cover_image": cover_url,
                "demo_persona_id": demo_persona_id or None,
                "intro_message": intro_message or None,
                "default_scene": default_scene or None,
                "locations": location_rows,
                "starting_scenarios": scenario_rows,
            }
        )

        for char_key in char_ids:
            if wid == cs.STANDALONE_SLUG:
                # Standalone roster is surfaced via library-only pass; skip internal bucket here.
                continue
            cdata = cs.load_world_entry(wid, char_key) or {}
            if not isinstance(cdata, dict):
                cdata = {}
            merged = load_character(wid, str(char_key)) or {}
            if not isinstance(merged, dict):
                merged = {}
            name = (cdata.get("name") or merged.get("name") or str(char_key) or "?").strip()
            raw_portrait = merged.get("portrait")
            if cdata.get("portrait"):
                raw_portrait = cdata.get("portrait")
            port_url = resolve_play_portrait_url(raw_portrait, wid, str(char_key)) or ""
            merged_for_badge = {**merged, **cdata}
            char_type = str(
                merged_for_badge.get("type") or cdata.get("type") or "character"
            ).strip().lower()
            personas_out.append(
                {
                    "world_id": wid,
                    "char_key": str(char_key),
                    "name": name,
                    "type": char_type,
                    "type_badge": _infer_persona_badge(merged_for_badge, str(char_key)),
                    "portrait": port_url,
                    "linked_worlds": cs.worlds_linked_to_character(str(char_key), index=link_index),
                    "starting_scenarios": normalize_starting_scenarios(merged_for_badge),
                }
            )

    _append_library_only_personas(personas_out, link_index=link_index)

    library_personas_out: List[Dict[str, Any]] = []
    try:
        from engine.studio.library_manager import list_personas

        for row in list_personas():
            if not isinstance(row, dict):
                continue
            cid = str(row.get("char_id") or "").strip()
            if not cid:
                continue
            port_url = resolve_play_portrait_url(row.get("portrait_url"), "standalone", cid) or ""
            library_personas_out.append(
                {
                    "world_id": "standalone",
                    "char_key": cid,
                    "char_id": cid,
                    "name": str(row.get("name") or cid).strip(),
                    "type": "persona",
                    "type_badge": "Persona",
                    "portrait": port_url,
                    "linked_worlds": cs.worlds_linked_to_character(cid, index=link_index),
                    "default_persona": row.get("default_persona") is True,
                    "is_default": row.get("is_default") is True or row.get("default_persona") is True,
                }
            )
    except Exception:
        library_personas_out = [
            r for r in personas_out if str(r.get("type") or "").strip().lower() == "persona"
        ]

    resume = build_home_resume_snapshot()

    return {
        "worlds": worlds_out,
        "personas": personas_out,
        "library_personas": library_personas_out,
        "resume": resume,
    }
