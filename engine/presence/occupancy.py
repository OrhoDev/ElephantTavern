"""Occupancy encounters — authored cast who belong at the current site."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from engine.location_context import (
    belongs_at_site,
    location_index_from_context,
    loose_location_key as _loose,
    site_key,
)
from engine.presence.chance import roll_encounter
from engine.presence.config import (
    DEFAULT_COOLDOWN_TURNS,
    DEFAULT_MAX_ARRIVALS,
    encounter_chance_from_record,
    encounter_cooldown_turns,
    encounter_max_arrivals,
    encounter_priority_from_record,
    encounters_enabled,
)
from engine.presence.roster import (
    add_entity_to_active_scene,
    is_entity_in_active_scene,
    remove_entity_from_active_scene,
    resolve_world_entity_key,
)

# Backward-compatible module constants
MAX_OCCUPANTS_PER_ARRIVAL = DEFAULT_MAX_ARRIVALS
ENCOUNTER_COOLDOWN_TURNS = DEFAULT_COOLDOWN_TURNS

_LOCATION_STATE_KEY = "_encounter_state"
_LAST_SEEN_KEY = "_encounter_last_location"
_SITE_LOCAL_INJECT_KEYS = "_site_local_inject_keys"


def current_location_label(context: Dict[str, Any]) -> str:
    return str(context.get("scene") or "").strip()


def _location_index(context: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return location_index_from_context(context)


_AUTHORED_LOCATION_KEYS = ("location", "work_location", "home_location")


def _authored_whereabouts(record: Dict[str, Any]) -> str:
    """Primary authored anchor for restore on drop (first non-empty in priority order)."""
    for key in _AUTHORED_LOCATION_KEYS:
        val = str((record or {}).get(key) or "").strip()
        if val:
            return val
    return ""


def _authored_belongs_at_site(
    record: Dict[str, Any],
    scene: str,
    index: Dict[str, Dict[str, Any]],
) -> bool:
    """True when any authored home/work/location field belongs at ``scene``."""
    if not isinstance(record, dict):
        return False
    for key in _AUTHORED_LOCATION_KEYS:
        val = str(record.get(key) or "").strip()
        if val and belongs_at_site(val, scene, index):
            return True
    return False


def _is_available(record: Dict[str, Any]) -> bool:
    if not isinstance(record, dict):
        return False
    if str(record.get("type") or "").strip().lower() == "persona":
        return False
    if record.get("dead") or record.get("is_dead"):
        return False
    return True


def list_eligible_occupants(
    context: Dict[str, Any],
    *,
    hint: str = "",
) -> List[Tuple[str, str, Dict[str, Any]]]:
    """``(roster_key, display_name, world_record)`` for off-scene matches at this site."""
    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) or {}
    scene = current_location_label(context)
    if not roster or not scene:
        return []
    index = _location_index(context)

    live_locations: Dict[str, str] = {}
    try:
        from engine.location_context import build_roster_location_map

        live_locations = build_roster_location_map(sm, context) or {}
    except Exception:
        live_locations = {}

    needle = _loose(hint)
    found: List[Tuple[str, str, Dict[str, Any]]] = []
    for key, record in roster.items():
        if not _is_available(record):
            continue
        display = str(record.get("name") or key).strip()
        if not display:
            continue
        if is_entity_in_active_scene(key, context):
            continue
        live = live_locations.get(display) or live_locations.get(display.lower())
        if live:
            if not belongs_at_site(live, scene, index):
                continue
        elif not _authored_belongs_at_site(record, scene, index):
            continue
        if needle and needle not in _loose(display) and needle not in _loose(
            " ".join(str(t) for t in (record.get("tags") or []))
        ):
            continue
        found.append((str(key), display, record if isinstance(record, dict) else {}))

    return found


def find_occupants(
    context: Dict[str, Any],
    *,
    hint: str = "",
    limit: Optional[int] = None,
    skip_chance: bool = False,
) -> List[Tuple[str, str]]:
    """Off-scene roster characters selected for inject (chance, priority, cap)."""
    scene = current_location_label(context)
    index = _location_index(context)
    site = site_key(scene, index) if scene else ""
    cap = encounter_max_arrivals(context) if limit is None else max(0, int(limit))

    eligible = list_eligible_occupants(context, hint=hint)
    if not eligible:
        return []

    rolled_in: List[Tuple[str, str, int]] = []
    for key, display, record in eligible:
        if not skip_chance:
            p = encounter_chance_from_record(record)
            if not roll_encounter(key, context, site, p):
                continue
        pri = encounter_priority_from_record(record)
        rolled_in.append((key, display, pri))

    rolled_in.sort(key=lambda row: (-row[2], row[1].lower()))
    return [(k, d) for k, d, _ in rolled_in[:cap]]


def find_occupants_with_meta(
    context: Dict[str, Any],
    *,
    hint: str = "",
    skip_chance: bool = False,
) -> Dict[str, Any]:
    """Diagnostics helper: eligible names, rolled in/out, final selection."""
    scene = current_location_label(context)
    index = _location_index(context)
    site = site_key(scene, index) if scene else ""
    cap = encounter_max_arrivals(context)

    eligible = list_eligible_occupants(context, hint=hint)
    eligible_names = [d for _, d, _ in eligible]

    rolled_in: List[str] = []
    rolled_out: List[str] = []
    selected_rows: List[Tuple[str, str, int]] = []

    for key, display, record in eligible:
        if skip_chance:
            pri = encounter_priority_from_record(record)
            selected_rows.append((key, display, pri))
            rolled_in.append(display)
            continue
        p = encounter_chance_from_record(record)
        if roll_encounter(key, context, site, p):
            pri = encounter_priority_from_record(record)
            selected_rows.append((key, display, pri))
            rolled_in.append(display)
        else:
            rolled_out.append(display)

    selected_rows.sort(key=lambda row: (-row[2], row[1].lower()))
    selected = [(k, d) for k, d, _ in selected_rows[:cap]]
    return {
        "eligible": eligible_names,
        "rolled_in": rolled_in,
        "rolled_out": rolled_out,
        "selected": selected,
        "selected_names": [d for _, d in selected],
    }


def _restore_leaver_location(context: Dict[str, Any], name: str, whereabouts: str) -> None:
    label = str(whereabouts or "").strip()
    shown = str(name or "").strip()
    if not label or not shown:
        return
    try:
        from engine.memory_store import (
            ensure_memory_event_id,
            get_entity_id_by_name,
            set_attribute,
            world_id_from_context,
        )

        wid = world_id_from_context(context)
        eid = get_entity_id_by_name(shown, world_id=wid)
        if not eid:
            return
        sid = ensure_memory_event_id(context)
        set_attribute(
            eid,
            "location.current",
            label,
            "text",
            source="occupancy",
            session_id=sid,
            turn_number=int(context.get("turn_count") or 0),
        )
    except Exception:
        pass


def drop_old_site_occupants(
    context: Dict[str, Any],
    departed_label: str,
) -> List[str]:
    departed_label = str(departed_label or "").strip()
    if not isinstance(context, dict) or not departed_label:
        return []
    if not encounters_enabled(context):
        return []

    from engine.context import is_session_player

    inject_keys = {
        str(k or "").strip().lower()
        for k in (context.get(_SITE_LOCAL_INJECT_KEYS) or [])
        if str(k or "").strip()
    }
    index = _location_index(context)
    sm = context.get("state_manager")
    world_roster = getattr(sm, "characters", None) or {}
    departed: List[str] = []
    for char in list(context.get("characters") or []):
        if not isinstance(char, dict):
            continue
        if is_session_player(char, context):
            continue
        name = str(char.get("name") or char.get("character_id") or "").strip()
        if not name:
            continue
        key = resolve_world_entity_key(name, context)
        if not key:
            cid = str(char.get("character_id") or char.get("char_key") or "").strip()
            if cid:
                key = resolve_world_entity_key(cid, context)
        roster_key = str(key or name or "").strip().lower()
        if not inject_keys or roster_key not in inject_keys:
            continue
        record = world_roster.get(key) if key else None
        if not isinstance(record, dict):
            continue
        if not _authored_belongs_at_site(record, departed_label, index):
            continue
        restore_label = _authored_whereabouts(record)
        ok, shown = remove_entity_from_active_scene(key or name, context)
        if not ok:
            continue
        departed.append(str(shown or name))
        _restore_leaver_location(context, str(shown or name), restore_label)
    return departed


def drop_locals_before_site_transfer(
    context: Dict[str, Any],
    *,
    user_input: str = "",
    narration: str = "",
) -> List[str]:
    if not isinstance(context, dict) or not encounters_enabled(context):
        return []
    from engine.location_context import (
        extract_explicit_location_label,
        same_site,
        should_skip_location_transfer,
    )

    label = extract_explicit_location_label(
        f"{user_input or ''}\n{narration or ''}",
        context,
    )
    if not label or should_skip_location_transfer(label, context):
        return []
    current = current_location_label(context)
    if not current:
        return []
    index = _location_index(context)
    if same_site(current, label, index):
        return []
    return drop_old_site_occupants(context, current)


def _commit_arrival(
    context: Dict[str, Any],
    occupants: List[Tuple[str, str]],
    *,
    reason: str,
) -> Optional[Dict[str, Any]]:
    arrived: List[str] = []
    ids: List[str] = []
    allowed = context.setdefault("_turn_allowed_spawns", [])
    for key, display in occupants:
        ok, name = add_entity_to_active_scene(key, context)
        if ok:
            shown = str(name or display)
            arrived.append(shown)
            ids.append(key)
            for token in (key, display, shown):
                low = str(token or "").strip().lower()
                if low and low not in allowed:
                    allowed.append(low)
    if not arrived:
        return None

    inject_list = context.setdefault(_SITE_LOCAL_INJECT_KEYS, [])
    if isinstance(inject_list, list):
        seen = {str(x or "").strip().lower() for x in inject_list if str(x or "").strip()}
        for key in ids:
            low = str(key or "").strip().lower()
            if low and low not in seen:
                inject_list.append(str(key))
                seen.add(low)

    label = current_location_label(context)
    pending = {"location": label, "names": arrived, "ids": ids, "reason": reason}
    context["pending_encounter"] = pending
    context[_LOCATION_STATE_KEY] = {
        "location": label,
        "site": site_key(label, _location_index(context)),
        "turn": int(context.get("turn_count") or 0),
    }
    return pending


def encounter_blocker(context: Dict[str, Any]) -> Optional[str]:
    if not encounters_enabled(context):
        return "systems_encounters_off"
    if context.get("combat_active"):
        return "combat_active"
    if str(context.get("_dpr_mode") or "").strip().lower() == "combat":
        return "dpr_combat"
    label = current_location_label(context)
    if not label:
        return "no_location"
    last = context.get(_LOCATION_STATE_KEY) or {}
    cooldown = encounter_cooldown_turns(context)
    try:
        since = int(context.get("turn_count") or 0) - int(last.get("turn"))
    except (TypeError, ValueError):
        since = None
    if since is not None and since < cooldown:
        return "cooldown"
    return None


def try_schedule_encounter(context: Dict[str, Any]) -> Dict[str, Any]:
    label = current_location_label(context)
    index = _location_index(context)
    current_site = site_key(label, index)
    previous_raw = context.get(_LAST_SEEN_KEY)
    previous_site = site_key(str(previous_raw), index) if previous_raw not in (None, "") else None

    if not label:
        return {"applied": False, "reason": "no_location"}
    if not encounters_enabled(context):
        return {"applied": False, "reason": "systems_encounters_off"}
    if previous_site is not None and previous_site == current_site:
        return {"applied": False, "reason": "same_site", "site": current_site}

    departed: List[str] = []
    if previous_raw not in (None, ""):
        departed = drop_old_site_occupants(context, str(previous_raw))

    blocker = encounter_blocker(context)
    if blocker:
        out = {"applied": False, "reason": blocker}
        if departed:
            out["departed"] = departed
        return out

    meta = find_occupants_with_meta(context)
    occupants = meta["selected"]
    out_base = {
        "eligible": meta.get("eligible") or [],
        "rolled_in": meta.get("rolled_in") or [],
        "rolled_out": meta.get("rolled_out") or [],
    }

    if not meta.get("eligible"):
        context[_LAST_SEEN_KEY] = current_site
        out = {
            "applied": False,
            "reason": "no_authored_occupants",
            "location": label,
            **out_base,
        }
        if departed:
            out["departed"] = departed
        return out

    if not occupants:
        context[_LAST_SEEN_KEY] = current_site
        out = {
            "applied": False,
            "reason": "chance_miss",
            "location": label,
            **out_base,
        }
        if departed:
            out["departed"] = departed
        return out

    pending = _commit_arrival(context, occupants, reason="occupancy")
    if not pending:
        out = {
            "applied": False,
            "reason": "roster_inject_failed",
            "location": label,
            **out_base,
        }
        if departed:
            out["departed"] = departed
        return out
    context[_LAST_SEEN_KEY] = current_site
    out = {
        "applied": True,
        "reason": "occupancy",
        "location": label,
        "names": pending["names"],
        **out_base,
    }
    if departed:
        out["departed"] = departed
    return out


def force_encounter(context: Dict[str, Any], hint: str = "") -> Dict[str, Any]:
    label = current_location_label(context)
    index = _location_index(context)
    if not label:
        return {"applied": False, "reason": "no_location"}
    if not encounters_enabled(context):
        return {"applied": False, "reason": "systems_encounters_off"}

    meta = find_occupants_with_meta(context, hint=hint, skip_chance=True)
    occupants = meta["selected"]
    out_base = {
        "eligible": meta.get("eligible") or [],
        "rolled_in": meta.get("rolled_in") or [],
        "rolled_out": meta.get("rolled_out") or [],
    }
    if not occupants:
        reason = "no_authored_occupants" if not meta.get("eligible") else "roster_inject_failed"
        return {"applied": False, "reason": reason, "location": label, **out_base}

    pending = _commit_arrival(context, occupants, reason="forced")
    if not pending:
        return {
            "applied": False,
            "reason": "roster_inject_failed",
            "location": label,
            **out_base,
        }
    context[_LAST_SEEN_KEY] = site_key(label, index)
    return {
        "applied": True,
        "reason": "forced",
        "location": label,
        "names": pending["names"],
        **out_base,
    }


def pending_encounter_directive(context: Dict[str, Any]) -> str:
    pending = context.get("pending_encounter")
    if not isinstance(pending, dict):
        return ""
    names = [str(n).strip() for n in (pending.get("names") or []) if str(n).strip()]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"
    place = str(pending.get("location") or "").strip()
    where = f" at {place}" if place else ""
    return (
        f"ARRIVAL (already true): {who} is now present{where}. Open on the arrival "
        "and give them a beat of presence. Do not bring in anyone else."
    )


def clear_pending_encounter(context: Dict[str, Any]) -> None:
    context.pop("pending_encounter", None)


def finalize_site_transfer(
    context: Dict[str, Any],
    *,
    previous: str,
    source: str,
) -> Dict[str, Any]:
    """Backward-compatible alias; prefer ``engine.presence.after_scene_commit``."""
    from engine.presence.commit import after_scene_commit

    return after_scene_commit(context, previous=previous, source=source)
