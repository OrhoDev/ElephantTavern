"""GM writes against live context + SQLite. Frontend stays a projection.

God Mode may jump mood intensity (the Analyst clamp is for model proposals).
Session-staged NPCs live on this save's roster only — never authored world JSON.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from engine.analyst.attributes import MOOD_TIER_BY_LABEL, is_mood_attribute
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


def canonical_mood_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if low in MOOD_TIER_BY_LABEL:
        return low
    for known in sorted(MOOD_TIER_BY_LABEL, key=len, reverse=True):
        if known in low:
            return known
    return raw[:80]


def mood_options() -> List[str]:
    seen = []
    for label in sorted(MOOD_TIER_BY_LABEL, key=lambda k: (MOOD_TIER_BY_LABEL[k], k)):
        if label not in seen:
            seen.append(label)
    return seen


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


def _set_live_mood(char: Dict[str, Any], value: str) -> None:
    st = char.setdefault("state", {})
    if not isinstance(st, dict):
        char["state"] = {"status": {"mood": value, "emotional_state": value}}
        return
    status = st.get("status")
    if not isinstance(status, dict):
        st["status"] = {"mood": value, "emotional_state": value}
        return
    status["mood"] = value
    status["emotional_state"] = value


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
        mood = (
            attrs.get("status.mood")
            or attrs.get("status.emotional_state")
            or ((char.get("state") or {}).get("status") or {}).get("mood")
        )
        stats = (char.get("state") or {}).get("stats") or {}
        loc = ""
        loc_obj = char.get("location")
        if isinstance(loc_obj, dict):
            loc = str(loc_obj.get("current") or "").strip()
        loc = str(attrs.get("location.current") or loc or "").strip()
        characters.append({
            "name": name,
            "mood": str(mood or "").strip(),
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
        "mood_options": mood_options(),
        "chrono": context.get("chrono") or {},
        "weather": str((context.get("session_prefs") or {}).get("weather") or ""),
    }


def _apply_attribute(context: Dict[str, Any], op: Dict[str, Any]) -> Tuple[bool, str]:
    entity = str(op.get("entity") or op.get("name") or "").strip()
    key = str(op.get("key") or op.get("attribute") or "").strip()
    if not entity or not key:
        return False, "attribute needs entity and key"
    value = op.get("value")
    if is_mood_attribute(key):
        value = canonical_mood_label(value)
        if not value:
            return False, "mood value required"
        key = "status.mood"
    char = _char_by_name(context, entity)
    eid = _ensure_entity(entity, context)
    if not eid:
        return False, f"no entity {entity}"
    sid = _session_event_id(context)
    turn = int(context.get("turn_count") or 0)
    val_type = "str"
    if isinstance(value, bool):
        val_type = "bool"
    elif isinstance(value, int) and not isinstance(value, bool):
        val_type = "int"
    elif isinstance(value, float):
        val_type = "float"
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
    if char and is_mood_attribute(key):
        _set_live_mood(char, str(value))
    if char and key == "location.current":
        label = str(value or "").strip()
        if label:
            _set_live_location(char, label)
    return True, key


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
    set_relation(
        subj_id,
        predicate,
        obj_id,
        strength=strength,
        valence=valence,
        memo=memo,
        source="god",
        session_id=_session_event_id(context),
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
    ok, spawned = add_entity_to_active_scene(name, context)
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
    mood = canonical_mood_label(op.get("mood"))
    if mood:
        _set_live_mood(char, mood)
    context.setdefault("characters", []).append(char)
    staged = context.setdefault("session_staged_npcs", [])
    if isinstance(staged, list) and name not in staged:
        staged.append(name)
    eid = _ensure_entity(name, context)
    sid = _session_event_id(context)
    turn = int(context.get("turn_count") or 0)
    if eid and mood:
        set_attribute(eid, "status.mood", mood, "str", source="god", session_id=sid, turn_number=turn)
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
    if not char:
        return False, f"not in scene: {name}"
    st = char.setdefault("state", {})
    stats = st.setdefault("stats", {})
    for field in ("hp", "max_hp", "energy", "max_energy"):
        if field in op and op[field] is not None:
            try:
                stats[field] = int(op[field])
            except (TypeError, ValueError):
                continue
    from engine.combat_state import sync_incapacitation_from_hp

    sync_incapacitation_from_hp(char)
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


_DISPATCH = {
    "attribute": _apply_attribute,
    "mood": lambda ctx, op: _apply_attribute(ctx, {**op, "key": "status.mood", "entity": op.get("entity") or op.get("name")}),
    "relation": _apply_relation,
    "location": _apply_location,
    "spawn": _apply_spawn,
    "stage": _apply_stage,
    "despawn": _apply_despawn,
    "combat": _apply_combat,
    "time": _apply_time,
    "weather": _apply_weather,
    "agenda": _apply_agenda,
    "vitals": _apply_vitals,
}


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
