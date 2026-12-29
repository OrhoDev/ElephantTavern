"""GM writes against live context + SQLite. Frontend stays a projection.

Session-staged NPCs live on this save's roster only — never authored world JSON.
Mood is not a stored stat.
"""

from __future__ import annotations

import copy
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.analyst.attributes import is_mood_attribute
from engine.memory_store import (
    create_entity,
    ensure_memory_event_id,
    get_active_relations,
    get_entity_id_by_name,
    push_state_to_db,
    set_attribute,
    set_relation,
    world_id_from_context,
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _world_id(context: Dict[str, Any]) -> str:
    return world_id_from_context(context)


def _session_event_id(context: Dict[str, Any]) -> Optional[int]:
    try:
        return ensure_memory_event_id(context)
    except Exception:
        return None


def _char_by_name(context: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    from engine.context.runtime import get_active_character

    return get_active_character(context, str(name or "").strip())


def _ensure_entity(name: str, context: Dict[str, Any], *, entity_type: str = "character") -> Optional[int]:
    wid = _world_id(context)
    token = str(name or "").strip()
    if not token:
        return None
    eid = get_entity_id_by_name(token, world_id=wid)
    if eid:
        return int(eid)
    return int(create_entity(token, entity_type, world_id=wid))


def _set_live_location(char: Dict[str, Any], label: str) -> None:
    loc = char.get("location")
    if isinstance(loc, dict):
        loc["current"] = label
    else:
        char["location"] = {"current": label}


def _set_live_relation(context: Dict[str, Any], subject: str, predicate: str, obj: str) -> None:
    subj = _char_by_name(context, subject)
    if not subj:
        return
    st = subj.setdefault("state", {})
    if not isinstance(st, dict):
        return
    rels = st.get("relationships")
    if not isinstance(rels, dict):
        rels = {}
        st["relationships"] = rels
    rels[str(obj).strip()] = str(predicate or "related").strip() or "related"


def catalog_spawn_names(context: Dict[str, Any]) -> List[str]:
    sm = context.get("state_manager")
    chars = getattr(sm, "characters", None) or {}
    names: List[str] = []
    for key, data in chars.items():
        if isinstance(data, dict):
            label = str(data.get("name") or key or "").strip()
        else:
            label = str(key or "").strip()
        if label and label not in names:
            names.append(label)
    return names


def god_snapshot(context: Dict[str, Any]) -> Dict[str, Any]:
    from engine.agenda_manager import get_active_agendas
    from engine.memory_store import get_entity_ids_by_names, resolve_entity_attributes_for_context

    roster = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    names = [str(c.get("name") or "").strip() for c in roster if c.get("name")]
    wid = ""
    try:
        wid = _world_id(context)
    except ValueError:
        wid = ""
    attrs_by_eid: Dict[int, Dict[str, Any]] = {}
    name_to_eid: Dict[str, int] = {}
    if names and wid:
        name_to_eid = get_entity_ids_by_names(names, world_id=wid)
        if name_to_eid:
            attrs_by_eid = resolve_entity_attributes_for_context(
                list(name_to_eid.values()), context
            )
    characters = []
    for char in roster:
        name = str(char.get("name") or "").strip()
        eid = name_to_eid.get(name)
        attrs = dict(attrs_by_eid.get(eid) or {}) if eid else {}
        attrs.pop("status.mood", None)
        attrs.pop("status.emotional_state", None)
        stats = (char.get("state") or {}).get("stats") or {}
        loc = ""
        loc_obj = char.get("location")
        if isinstance(loc_obj, dict):
            loc = str(loc_obj.get("current") or "").strip()
        loc = str(attrs.get("location.current") or loc or "").strip()
        characters.append({
            "name": name,
            "location": loc,
            "hp": stats.get("hp"),
            "max_hp": stats.get("max_hp"),
            "energy": stats.get("energy"),
            "session_staged": bool(char.get("session_staged")),
            "attributes": {
                k: v for k, v in attrs.items()
                if str(k).startswith(("status.", "location.", "inventory.", "knowledge."))
            },
        })
    sid = context.get("memory_session_id") or context.get("session_id")
    relations = []
    try:
        relations = get_active_relations(sid, context)
    except Exception:
        relations = []
    agendas = []
    try:
        agendas = get_active_agendas(
            str(sid or ""), world_id=wid or None, context=context, include_done=True
        )
    except Exception:
        agendas = []
    return {
        "scene": str(context.get("scene") or ""),
        "combat_active": bool(context.get("combat_active")),
        "characters": characters,
        "relations": relations,
        "agendas": agendas,
        "catalog": catalog_spawn_names(context),
        "chrono": context.get("chrono") or {},
        "weather": str((context.get("session_prefs") or {}).get("weather") or ""),
        "itinerary": list(context.get("session_itinerary") or [])[:12]
        if isinstance(context.get("session_itinerary"), list)
        else [],
        "commitments": list(context.get("session_commitments") or [])[:12]
        if isinstance(context.get("session_commitments"), list)
        else [],
    }


def _sync_live_condition(char: Dict[str, Any], value: Any) -> None:
    """Mirror analyst condition keys onto live roster status."""
    from engine.status_mechanics import (
        apply_status_to_character,
        remove_status_from_character,
        status_is_known,
    )

    raw = value
    if isinstance(raw, (list, tuple)):
        # Replace-style list write: clear unknown, apply known.
        wanted = [str(x).strip() for x in raw if str(x or "").strip()]
        existing = list((char.get("state") or {}).get("conditions") or [])
        for old in list(existing):
            if old not in wanted:
                remove_status_from_character(char, old)
        for name in wanted:
            if status_is_known(name):
                apply_status_to_character(char, name)
            else:
                st = char.setdefault("state", {})
                conds = st.setdefault("conditions", [])
                if isinstance(conds, list) and name not in conds:
                    conds.append(name)
        return
    text = str(raw or "").strip()
    if not text or text.lower() in ("none", "null", "clear", "false", "0"):
        st = char.setdefault("state", {})
        st["conditions"] = []
        return
    if text.lower().startswith("clear:") or text.lower().startswith("-"):
        token = text.split(":", 1)[-1].lstrip("-").strip()
        if token:
            remove_status_from_character(char, token)
        return
    if status_is_known(text):
        apply_status_to_character(char, text)
    else:
        st = char.setdefault("state", {})
        conds = st.setdefault("conditions", [])
        if isinstance(conds, list) and text not in conds:
            conds.append(text)


def _apply_attribute(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    entity = str(op.get("entity") or op.get("name") or "").strip()
    key = str(op.get("key") or op.get("attribute") or "").strip()
    if not entity or not key:
        return False, "attribute needs entity and key"
    value = op.get("value")
    if is_mood_attribute(key):
        return False, "mood is not stored"
    char = _char_by_name(context, entity)
    eid = _ensure_entity(entity, context)
    if not eid:
        return False, f"no entity {entity}"
    key_l = key.lower()
    parked = None
    # Live pocket / status first — same paths analyst ESE uses — then durable attr.
    if key_l.startswith("inventory.") and char is None:
        from engine.presence.carried import park_absent_for_edit

        parked = park_absent_for_edit(context, entity)
        if parked is None:
            return False, f"not in scene: {entity}"
        char = parked
    if key_l.startswith("inventory."):
        from engine.ese.attributes import _apply_inventory_attribute

        change = {"entity": entity, "new_value": value}
        if not _apply_inventory_attribute(
            change,
            key,
            context,
            turn_events=None,
            turn_number=int(context.get("turn_count") or 0),
        ):
            if parked is not None:
                _drop_parked(context, parked)
            return False, str(change.get("flag") or f"inventory rejected: {key}")
        if change.get("item_id"):
            key = f"inventory.{change['item_id']}"
    elif char and key_l in ("status.condition", "status.conditions"):
        _sync_live_condition(char, value)
    else:
        from engine.analyst.attributes import is_technique_unlock_key
        from engine.ese.attributes import _apply_technique_unlock_attribute

        if is_technique_unlock_key(key_l):
            change = {"entity": entity, "new_value": value}
            if not _apply_technique_unlock_attribute(change, key, context, turn_events=None):
                return False, str(change.get("flag") or f"technique rejected: {key}")
    sid = _session_event_id(context)
    turn = int(context.get("turn_count") or 0)
    val_type = "str"
    if isinstance(value, bool):
        val_type = "bool"
    elif isinstance(value, int) and not isinstance(value, bool):
        val_type = "int"
    elif isinstance(value, float):
        val_type = "float"
    elif isinstance(value, (list, dict)):
        import json as _json

        val_type = "json"
        value = _json.dumps(value)
    set_attribute(
        eid,
        key,
        value,
        val_type,
        confidence=1.0,
        source="god",
        session_id=sid,
        turn_number=turn,
    )
    if char and key_l == "location.current":
        label = str(value or "").strip()
        if label:
            _set_live_location(char, label)
    if char and (
        key_l.startswith("inventory.")
        or key_l.startswith("status.")
        or key_l.startswith("vitals.")
    ):
        try:
            push_state_to_db(
                char,
                session_id=context.get("memory_session_id"),
                turn_number=turn,
                world_id=_world_id(context),
            )
        except Exception:
            pass
    if parked is not None:
        from engine.presence.carried import unpark_absent

        unpark_absent(context, parked)
    elif char and (
        key_l.startswith("inventory.")
        or key_l.startswith("status.")
        or key_l.startswith("vitals.")
        or key_l.startswith("technique.")
    ):
        from engine.presence.carried import note_present_sheet

        note_present_sheet(context, char)
    return True, key


def _drop_parked(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    roster = context.get("characters")
    if isinstance(roster, list):
        context["characters"] = [row for row in roster if row is not character]


def _apply_relation(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    subject = str(op.get("subject") or "").strip()
    obj = str(op.get("object") or op.get("target") or "").strip()
    predicate = str(op.get("predicate") or op.get("relation") or "").strip() or "related"
    if not subject or not obj:
        return False, "relation needs subject and object"
    subj_id = _ensure_entity(subject, context)
    obj_id = _ensure_entity(obj, context)
    if not subj_id or not obj_id:
        return False, "relation entities missing"
    strength = op.get("strength", 0.5)
    try:
        strength = max(0.0, min(1.0, float(strength)))
    except (TypeError, ValueError):
        strength = 0.5
    valence = str(op.get("valence") or "neutral").strip().lower() or "neutral"
    if valence not in {"positive", "negative", "neutral"}:
        valence = "neutral"
    memo = str(op.get("memo") or "").strip() or None
    visibility = op.get("visibility")
    set_relation(
        subj_id,
        predicate,
        obj_id,
        strength=strength,
        valence=valence,
        memo=memo,
        source="god",
        session_id=_session_event_id(context),
        visibility=str(visibility).strip() if visibility else None,
        source_turn=context.get("turn_count"),
        replace_pair=True,
    )
    _set_live_relation(context, subject, predicate, obj)
    return True, predicate


def _apply_location(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    label = str(op.get("label") or op.get("scene") or op.get("value") or "").strip()
    entity = str(op.get("entity") or "").strip()
    if not label:
        return False, "location label required"
    if entity:
        char = _char_by_name(context, entity)
        if not char:
            return False, f"not in scene: {entity}"
        _set_live_location(char, label)
        eid = _ensure_entity(entity, context)
        if eid:
            set_attribute(
                eid,
                "location.current",
                label,
                "str",
                source="god",
                session_id=_session_event_id(context),
                turn_number=int(context.get("turn_count") or 0),
            )
        return True, label
    from engine.presence.boundary import commit_scene_with_side_effects

    info = commit_scene_with_side_effects(context, label, source="god_mode")
    return True, str((info or {}).get("label") or label)


def _apply_spawn(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.presence import add_entity_to_active_scene

    name = str(op.get("name") or op.get("entity") or "").strip()
    if not name:
        return False, "spawn name required"
    ok, spawned = add_entity_to_active_scene(name, context, raise_dead=True)
    if ok:
        return True, spawned or name
    if spawned:
        return False, "already in scene"
    return False, "not in catalog"


def _session_slug(name: str) -> str:
    slug = _SLUG_RE.sub("_", str(name or "").strip().lower()).strip("_")
    return slug[:40] or "staged"


def _apply_stage(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    """Mint a session-only NPC onto the live roster. Never writes worlds/*/ JSON."""
    name = str(op.get("name") or "").strip()
    if not name:
        return False, "stage name required"
    if _char_by_name(context, name):
        return False, "already in scene"
    sm = context.get("state_manager")
    if sm is not None and sm.get_character(name):
        ok, spawned = _apply_spawn(context, {"name": name})
        if ok:
            return True, spawned
    hp = op.get("hp", 40)
    try:
        hp = max(1, int(hp))
    except (TypeError, ValueError):
        hp = 40
    scene = str(context.get("scene") or "").strip()
    char: Dict[str, Any] = {
        "name": name,
        "character_id": f"session:{_session_slug(name)}",
        "session_staged": True,
        "appearance": str(op.get("appearance") or "").strip(),
        "personality": str(op.get("personality") or "").strip(),
        "location": {"current": scene},
        "state": {
            "stats": {"hp": hp, "max_hp": hp},
            "status": {},
        },
    }
    context.setdefault("characters", []).append(char)
    staged = context.setdefault("session_staged_npcs", [])
    if isinstance(staged, list) and name not in staged:
        staged.append(name)
    eid = _ensure_entity(name, context)
    sid = _session_event_id(context)
    turn = int(context.get("turn_count") or 0)
    if eid and scene:
        set_attribute(eid, "location.current", scene, "str", source="god", session_id=sid, turn_number=turn)
    if bool(op.get("combat")):
        context["combat_active"] = True
    return True, name


def _apply_despawn(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.presence import remove_entity_from_active_scene

    name = str(op.get("name") or op.get("entity") or "").strip()
    if not name:
        return False, "despawn name required"
    char = _char_by_name(context, name)
    if char and char.get("session_staged"):
        from engine.presence.carried import remember_departure

        remember_departure(context, char)
        context["characters"] = [
            c for c in (context.get("characters") or [])
            if not (isinstance(c, dict) and str(c.get("name") or "").strip().lower() == name.lower())
        ]
        return True, name
    ok, removed = remove_entity_from_active_scene(name, context, allow_player=False)
    if ok:
        return True, removed or name
    return False, "not in scene"


def _apply_combat(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    active = bool(op.get("active") if "active" in op else op.get("combat_active"))
    context["combat_active"] = active
    # Manual /combat on stays through peaceful turns. /combat off clears the lock.
    # An explicit analyst combat_state of false also clears it.
    if active:
        context["_combat_manual"] = True
    else:
        context.pop("_combat_manual", None)
    return True, "on" if active else "off"


def _apply_time(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.memory_store import advance_world_clock

    try:
        mins = int(op.get("minutes") or op.get("minutes_passed") or 0)
    except (TypeError, ValueError):
        mins = 0
    if mins <= 0:
        return False, "minutes required"
    advance_world_clock(
        context.get("memory_session_id") or context.get("session_id"),
        mins,
        context,
    )
    return True, str(mins)


def _apply_weather(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    weather = str(op.get("weather") or op.get("value") or "").strip()[:120]
    sp = context.setdefault("session_prefs", {})
    if not isinstance(sp, dict):
        sp = {}
        context["session_prefs"] = sp
    sp["weather"] = weather
    return True, weather or "(clear)"


def _apply_agenda(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.agenda_manager import (
        complete_session_agenda_by_template_id,
        hydrate_agendas_for_context,
        seed_entity_agendas,
    )
    from engine.memory.identity import ensure_memory_event_id
    from engine.memory_store import world_id_from_context

    action = str(op.get("action") or "create").strip().lower()
    if action == "create":
        entity = str(op.get("entity") or "").strip()
        goal = str(op.get("goal") or "").strip()
        if not entity or not goal:
            return False, "agenda needs entity and goal"
        eid = _ensure_entity(entity, context)
        if not eid:
            return False, "agenda entity missing"
        row = {
            "goal": goal,
            "priority": op.get("priority", 3),
            "blocking_condition": op.get("blocking_condition") or "",
        }
        if op.get("agenda_key"):
            row["agenda_key"] = op.get("agenda_key")
        if op.get("requires_agenda_key"):
            row["requires_agenda_key"] = op.get("requires_agenda_key")
        n = seed_entity_agendas(eid, [row])
        hydrate_agendas_for_context(context)
        return True, goal if n else "exists"
    try:
        agenda_id = int(op.get("id") or 0)
    except (TypeError, ValueError):
        agenda_id = 0
    if agenda_id <= 0:
        return False, "agenda id required"
    if action == "resolve":
        sid = ensure_memory_event_id(context)
        turn = int(context.get("turn_count") or 0)
        try:
            wid = world_id_from_context(context)
        except ValueError:
            wid = None
        goal = complete_session_agenda_by_template_id(sid, agenda_id, turn, world_id=wid)
        if not goal:
            return False, "not active"
        return True, "resolved"
    return False, "progress updates disabled; use resolve"


def _apply_vitals(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    name = str(op.get("name") or op.get("entity") or "").strip()
    char = _char_by_name(context, name)
    updates = {}
    for field in ("hp", "max_hp", "energy", "max_energy"):
        if field in op and op[field] is not None:
            try:
                updates[field] = int(op[field])
            except (TypeError, ValueError):
                continue
    if not char:
        from engine.presence.carried import overwrite_absent_stats

        if overwrite_absent_stats(context, name, updates):
            return True, name
        return False, f"not in scene: {name}"
    st = char.setdefault("state", {})
    stats = st.setdefault("stats", {})
    stats.update(updates)
    from engine.combat_state import sync_incapacitation_from_hp
    from engine.presence.carried import note_present_sheet

    sync_incapacitation_from_hp(char)
    note_present_sheet(context, char)
    try:
        push_state_to_db(
            char,
            session_id=context.get("memory_session_id"),
            turn_number=context.get("turn_count"),
            world_id=_world_id(context),
        )
    except Exception:
        pass
    return True, name


def _apply_cooldown(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    name = str(op.get("name") or op.get("entity") or "").strip()
    tech = str(op.get("technique") or op.get("key") or op.get("id") or "").strip()
    char = _char_by_name(context, name)
    if not tech:
        return False, "cooldown needs technique"
    if not char:
        clear = bool(op.get("clear")) or str(op.get("value") or "").strip().lower() in {
            "clear", "0", "none", "false",
        }
        if clear:
            turns_left = None
        else:
            try:
                turns_left = int(op.get("turns") if op.get("turns") is not None else op.get("value") or 1)
            except (TypeError, ValueError):
                turns_left = 1
        from engine.presence.carried import overwrite_absent_cooldown

        if overwrite_absent_cooldown(
            context, name, tech, turns=turns_left, clear=clear
        ):
            return True, tech
        return False, f"not in scene: {name}"
    st = char.setdefault("state", {})
    cds = st.setdefault("cooldowns", {})
    if not isinstance(cds, dict):
        cds = {}
        st["cooldowns"] = cds
    clear = bool(op.get("clear")) or str(op.get("value") or "").strip().lower() in {
        "clear", "0", "none", "false",
    }
    if clear:
        cds.pop(tech, None)
    else:
        try:
            turns = int(op.get("turns") if op.get("turns") is not None else op.get("value") or 1)
        except (TypeError, ValueError):
            turns = 1
        cds[tech] = max(0, turns)
    from engine.presence.carried import note_present_sheet

    note_present_sheet(context, char)
    try:
        push_state_to_db(
            char,
            session_id=context.get("memory_session_id"),
            turn_number=context.get("turn_count"),
            world_id=_world_id(context),
        )
    except Exception:
        pass
    return True, tech


def _apply_secret(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.secrets import record_discovery, revoke_discovery

    action = str(op.get("action") or "discover").strip().lower()
    secret_id = str(op.get("secret_id") or op.get("id") or op.get("secret") or "").strip()
    audience = str(op.get("audience") or op.get("entity") or op.get("name") or "").strip()
    if not secret_id:
        return False, "secret needs secret_id"
    if action in ("revoke", "clear", "remove"):
        ok = revoke_discovery(context, secret_id, audience)
        return (True, secret_id) if ok else (False, f"secret not found: {secret_id}")
    if not audience:
        return False, "secret discover needs audience"
    ok = record_discovery(context, secret_id, audience)
    return (True, secret_id) if ok else (False, f"already known: {secret_id}")


def _apply_relation_clear(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.memory_store import delete_relation

    subject = str(op.get("subject") or op.get("entity") or op.get("name") or "").strip()
    obj = str(op.get("object") or op.get("target") or "").strip()
    predicate = str(op.get("predicate") or op.get("relation") or "").strip() or "related"
    if not subject or not obj:
        return False, "relation_clear needs subject and object"
    subj_id = _ensure_entity(subject, context)
    obj_id = _ensure_entity(obj, context)
    if not subj_id or not obj_id:
        return False, "relation entities missing"
    try:
        wid = _world_id(context)
    except ValueError as ex:
        return False, str(ex)
    sid = _session_event_id(context)
    if not sid:
        return False, "relation_clear needs a live session"
    try:
        delete_relation(
            subj_id,
            predicate,
            obj_id,
            session_id=sid,
            world_id=wid,
        )
    except Exception as ex:
        return False, str(ex)
    subj = _char_by_name(context, subject)
    if subj:
        st = subj.setdefault("state", {})
        rels = st.get("relationships")
        if isinstance(rels, dict):
            rels.pop(obj, None)
            # Also try case-insensitive key match
            for k in list(rels.keys()):
                if str(k).strip().lower() == obj.lower():
                    rels.pop(k, None)
    return True, predicate


def _apply_itinerary(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.session_itinerary import apply_itinerary_change

    action = str(op.get("action") or "").strip().lower()
    change: Dict[str, Any] = {"action": action}
    if action == "set_stops":
        stops = op.get("stops")
        if isinstance(stops, list):
            change["stops"] = stops
        elif op.get("label"):
            change["stops"] = [{"label": str(op.get("label"))}]
        else:
            return False, "itinerary set_stops needs stops or label"
    elif action == "complete_stop":
        change["stop_id"] = str(op.get("stop_id") or op.get("id") or "").strip()
    elif action == "clear":
        pass
    else:
        return False, "itinerary action must be set_stops|complete_stop|clear"
    if not apply_itinerary_change(context, change):
        return False, str(change.get("flag") or "itinerary rejected")
    return True, action


def _apply_commitment(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.director.promises import session_commitments_list

    action = str(op.get("action") or "set").strip().lower()
    rows = session_commitments_list(context)
    if action == "clear":
        context["session_commitments"] = []
        return True, "cleared"
    if action in ("keep", "break", "resolve"):
        cid = str(op.get("id") or "").strip()
        status = "kept" if action == "keep" else "broken"
        found = False
        for row in rows:
            if not cid or str(row.get("id") or "") == cid:
                row["status"] = status
                found = True
                if cid:
                    break
        if not found:
            return False, "commitment not found"
        context["session_commitments"] = rows
        return True, status
    # add / set
    what = str(op.get("what") or op.get("label") or "").strip()
    if not what:
        return False, "commitment needs what"
    who = str(op.get("who") or op.get("entity") or "").strip() or "Someone"
    with_name = str(op.get("with") or op.get("object") or "").strip() or "player"
    cid = _SLUG_RE.sub("_", what.lower()).strip("_")[:40] or "promise"
    rows.append({
        "id": cid,
        "who": who,
        "with": with_name,
        "what": what,
        "status": str(op.get("status") or "open").strip() or "open",
    })
    context["session_commitments"] = rows[:12]
    return True, cid


def _apply_story_card(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    from engine.story_objects import ensure_item_card, set_card_fact

    slug = str(op.get("slug") or op.get("id") or op.get("catalog_id") or "").strip()
    label = str(op.get("label") or slug).strip()
    if not slug and not label:
        return False, "story_card needs slug or label"
    eid = ensure_item_card(
        context,
        slug=slug or label,
        label=label,
        catalog_id=str(op.get("catalog_id") or "").strip(),
        turn_number=int(context.get("turn_count") or 0),
    )
    if not eid:
        return False, "story_card mint failed"
    key = str(op.get("key") or "label").strip()
    value = op.get("value", label)
    if key and key != "label":
        set_card_fact(
            context,
            int(eid),
            key,
            value,
            turn_number=int(context.get("turn_count") or 0),
            source="god",
        )
    return True, str(eid)


_DISPATCH = {
    "attribute": _apply_attribute,
    "mood": lambda ctx, op: _apply_attribute(ctx, {**op, "key": "status.mood", "entity": op.get("entity") or op.get("name")}),
    "relation": _apply_relation,
    "relation_clear": _apply_relation_clear,
    "location": _apply_location,
    "spawn": _apply_spawn,
    "stage": _apply_stage,
    "despawn": _apply_despawn,
    "combat": _apply_combat,
    "time": _apply_time,
    "weather": _apply_weather,
    "agenda": _apply_agenda,
    "vitals": _apply_vitals,
    "cooldown": _apply_cooldown,
    "secret": _apply_secret,
    "itinerary": _apply_itinerary,
    "commitment": _apply_commitment,
    "story_card": _apply_story_card,
}


_LIVE_CONTEXT_SKIP = frozenset({"state_manager"})


def _open_loaded_connection(path: Any) -> sqlite3.Connection:
    """Connection that can read a snapshot of a database which uses sqlite-vec."""
    from engine.memory import schema as mem_schema
    from engine.sqlite_connect import connect_sqlite

    conn = connect_sqlite(path)
    if mem_schema._SQLITE_VEC_AVAILABLE and mem_schema._sqlite_vec is not None:
        try:
            conn.enable_load_extension(True)
            mem_schema._sqlite_vec.load(conn)
            conn.enable_load_extension(False)
        except Exception:
            pass
    return conn


def _snapshot_memory_db() -> Dict[str, Any]:
    """Consistent copy of the memory database before a god-edit batch.

    God ops commit on their own connections, so the request cannot share one
    SQL transaction with them. A backup taken here is what a failed batch
    restores. Unshared ``:memory:`` has nothing to restore across connections.
    """
    from engine.memory.schema import _connect, resolve_db_path

    path = resolve_db_path()
    text = str(path)
    snap: Dict[str, Any] = {"kind": "unavailable", "conn": None, "path": text, "error": ""}
    if text == ":memory:":
        snap["error"] = "unshared :memory: database cannot roll back across connections"
        return snap
    if not text.startswith("file:"):
        file_path = Path(text)
        if not file_path.exists():
            snap["kind"] = "absent"
            snap["path"] = file_path
            return snap
    src = None
    dest = None
    try:
        src = _connect()
        dest = _open_loaded_connection(":memory:")
        src.backup(dest)
    except Exception as ex:
        if dest is not None:
            try:
                dest.close()
            except Exception:
                pass
        snap["error"] = str(ex)
        return snap
    finally:
        if src is not None:
            try:
                src.close()
            except Exception:
                pass
    snap["kind"] = "ok"
    snap["conn"] = dest
    return snap


def _close_db_snapshot(snap: Dict[str, Any]) -> None:
    conn = snap.get("conn")
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        pass
    snap["conn"] = None


def _restore_memory_db(snap: Dict[str, Any]) -> Optional[str]:
    """Put the memory database back. Returns a note when that could not be done."""
    kind = snap.get("kind")
    if kind == "absent":
        file_path = snap.get("path")
        if not isinstance(file_path, Path):
            return "memory database path was missing from the rollback snapshot"
        for candidate in (
            file_path,
            Path(str(file_path) + "-wal"),
            Path(str(file_path) + "-shm"),
        ):
            try:
                candidate.unlink(missing_ok=True)
            except OSError as ex:
                return f"memory database created by the failed batch was not removed: {ex}"
        return None
    if kind != "ok" or snap.get("conn") is None:
        detail = str(snap.get("error") or "no snapshot")
        return f"memory database was not restored: {detail}"
    from engine.memory.schema import _connect

    dst = None
    try:
        dst = _connect()
        snap["conn"].backup(dst)
    except Exception as ex:
        return f"memory database was not restored: {ex}"
    finally:
        if dst is not None:
            try:
                dst.close()
            except Exception:
                pass
    return None


def _snapshot_live_context(context: Dict[str, Any]) -> tuple[Dict[str, Any], List[str]]:
    snap: Dict[str, Any] = {}
    failed: List[str] = []
    for key, value in list(context.items()):
        if key in _LIVE_CONTEXT_SKIP:
            continue
        try:
            snap[key] = copy.deepcopy(value)
        except Exception:
            failed.append(str(key))
    return snap, failed


def _restore_live_context(
    context: Dict[str, Any],
    snap: Dict[str, Any],
    failed: List[str],
) -> None:
    skip = set(_LIVE_CONTEXT_SKIP) | set(failed)
    for key in list(context.keys()):
        if key in skip or key in snap:
            continue
        context.pop(key, None)
    for key, value in snap.items():
        context[key] = value


def _snapshot_authored_cards(context: Dict[str, Any]) -> Any:
    """Copy catalog cards so a failed batch can undo in-place sheet edits.

    Roster rows are often shallow copies of these dicts. Restoring only the
    roster list would leave the catalog card on the mutated object.
    """
    sm = context.get("state_manager")
    cards = getattr(sm, "characters", None)
    if not isinstance(cards, dict):
        return None
    try:
        return {key: copy.deepcopy(value) for key, value in cards.items()}
    except Exception:
        return "failed"


def _restore_authored_cards(context: Dict[str, Any], snap: Any) -> Optional[str]:
    if snap is None:
        return None
    if snap == "failed":
        return "authored character cards could not be restored"
    sm = context.get("state_manager")
    cards = getattr(sm, "characters", None)
    if not isinstance(cards, dict) or not isinstance(snap, dict):
        return "authored character cards could not be restored"
    for key in list(cards.keys()):
        if key not in snap:
            cards.pop(key, None)
    for key, value in snap.items():
        current = cards.get(key)
        restored = copy.deepcopy(value)
        if isinstance(current, dict) and isinstance(restored, dict):
            current.clear()
            current.update(restored)
        else:
            cards[key] = restored
    return None


def _memory_snapshot_usable(snap: Dict[str, Any]) -> Optional[str]:
    """None when a failed batch can be put back. Otherwise the reason it cannot."""
    kind = snap.get("kind")
    if kind == "absent" and isinstance(snap.get("path"), Path):
        return None
    if kind == "ok" and snap.get("conn") is not None:
        return None
    detail = str(snap.get("error") or "no snapshot")
    return f"memory database backup failed: {detail}"


def apply_god_edit_batch(
    context: Dict[str, Any],
    ops: List[Dict[str, Any]],
    *,
    on_success: Any = None,
) -> Dict[str, Any]:
    """Apply one God edit request as a single unit.

    ``apply_god_ops`` still runs each op. Those helpers commit on their own
    connections, so this snapshot is the transaction boundary. Ops do not run
    until that backup exists. Any error, including ``on_success``, rolls the
    live context and the memory database back to the start of the request.
    ``committed`` is true only when every op succeeded and ``on_success``
    returned. The backup stays open until then.
    """
    if not isinstance(context, dict):
        return {"applied": [], "errors": ["no context"], "committed": False}
    live, live_failed = _snapshot_live_context(context)
    authored = _snapshot_authored_cards(context)
    db = _snapshot_memory_db()
    backup_error = _memory_snapshot_usable(db)
    if backup_error:
        _close_db_snapshot(db)
        return {"applied": [], "errors": [backup_error], "committed": False}

    def _rollback() -> List[str]:
        _restore_live_context(context, live, live_failed)
        notes = [
            str(note)
            for note in (
                _restore_authored_cards(context, authored),
                _restore_memory_db(db),
            )
            if note
        ]
        _close_db_snapshot(db)
        if live_failed:
            notes.append("live context keys not restored: " + ", ".join(live_failed))
        return notes

    try:
        result = apply_god_ops(context, ops)
    except Exception:
        _rollback()
        raise
    if result.get("errors"):
        notes = _rollback()
        errors = [str(err) for err in (result.get("errors") or [])]
        errors.extend(notes)
        return {"applied": [], "errors": errors, "committed": False}
    if on_success is not None:
        try:
            on_success()
        except Exception as ex:
            notes = _rollback()
            errors = [str(ex)]
            errors.extend(notes)
            return {"applied": [], "errors": errors, "committed": False}
    _close_db_snapshot(db)
    result["committed"] = True
    return result


def apply_god_ops(context: Dict[str, Any], ops: List[Dict[str, Any]]) -> Dict[str, Any]:
    applied: List[Dict[str, Any]] = []
    errors: List[str] = []
    if not isinstance(context, dict):
        return {"applied": [], "errors": ["no context"]}
    for raw in ops or []:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("op") or raw.get("type") or "").strip().lower()
        fn = _DISPATCH.get(kind)
        if not fn:
            errors.append(f"unknown op {kind or '(empty)'}")
            continue
        try:
            ok, detail = fn(context, raw)
        except ValueError as ex:
            errors.append(str(ex))
            continue
        if ok:
            applied.append({"op": kind, "detail": detail})
        else:
            errors.append(str(detail))
    return {"applied": applied, "errors": errors}


def authored_character_files_unchanged(context: Dict[str, Any], before: Dict[str, Any]) -> bool:
    """True when StateManager.characters identity matches a pre-op snapshot."""
    sm = context.get("state_manager")
    now = getattr(sm, "characters", None) or {}
    return now is before or set((now or {}).keys()) == set((before or {}).keys())
