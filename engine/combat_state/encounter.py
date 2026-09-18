"""Occupancy encounters — authored cast who already belong at the current site.

The engine, not the narrator, decides who is present. When the session enters a
new *site* (a leaf place, or the parent building/market a room sits inside),
Python puts authored occupants on the active roster *before* narration and
leaves a ``pending_encounter`` note asking the narrator to write the arrival.

A site is containment, not a map: sibling rooms share a parent, so walking
Kitchen → Living Room is not an arrival. Child-room whereabouts still count at
the parent. Nobody is invented. Barge-in ("push") arrivals stay out of scope.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from engine.location_context import (
    belongs_at_site,
    location_index_from_context,
    loose_location_key as _loose,
    site_key,
)
from engine.scene_roster import add_entity_to_active_scene, is_entity_in_active_scene

MAX_OCCUPANTS_PER_ARRIVAL = 2
ENCOUNTER_COOLDOWN_TURNS = 8

_LOCATION_STATE_KEY = "_encounter_state"
_LAST_SEEN_KEY = "_encounter_last_location"


def encounters_enabled(context: Dict[str, Any]) -> bool:
    """Session flag, with a safe default for saves made before the flag existed."""
    systems = context.get("systems") or {}
    flag = systems.get("encounters")
    if isinstance(flag, bool):
        return flag
    if context.get("memory_isolated") or context.get("chat_mode") == "character_dm":
        return False
    return True


def current_location_label(context: Dict[str, Any]) -> str:
    return str(context.get("scene") or "").strip()


def _location_index(context: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return location_index_from_context(context)


def _authored_whereabouts(record: Dict[str, Any]) -> str:
    for key in ("location", "home_location"):
        val = str((record or {}).get(key) or "").strip()
        if val:
            return val
    return ""


def _is_available(record: Dict[str, Any]) -> bool:
    if not isinstance(record, dict):
        return False
    if str(record.get("type") or "").strip().lower() == "persona":
        return False
    if record.get("dead") or record.get("is_dead"):
        return False
    return True


def find_occupants(
    context: Dict[str, Any],
    *,
    hint: str = "",
    limit: int = MAX_OCCUPANTS_PER_ARRIVAL,
) -> List[Tuple[str, str]]:
    """Off-scene roster characters whose whereabouts place them at this *site*.

    A site is the root of the authored parent tree: people in a child room
    belong at the parent, and sibling rooms share one site. Unauthored labels
    still match only themselves.

    Returns ``(roster_key, display_name)`` pairs, name-sorted so the same state
    always picks the same cast.
    """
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
    found: List[Tuple[str, str]] = []
    for key, record in roster.items():
        if not _is_available(record):
            continue
        display = str(record.get("name") or key).strip()
        if not display:
            continue
        if is_entity_in_active_scene(key, context):
            continue
        whereabouts = (
            live_locations.get(display)
            or live_locations.get(display.lower())
            or _authored_whereabouts(record)
        )
        if not belongs_at_site(whereabouts, scene, index):
            continue
        if needle and needle not in _loose(display) and needle not in _loose(
            " ".join(str(t) for t in (record.get("tags") or []))
        ):
            continue
        found.append((str(key), display))

    found.sort(key=lambda pair: pair[1].lower())
    return found[: max(0, int(limit))]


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
    """Reason not to bring anyone in this turn, else None."""
    if not encounters_enabled(context):
        return "systems_encounters_off"
    if context.get("combat_active"):
        return "combat_active"
    if str(context.get("_dpr_mode") or "").strip().lower() == "combat":
        return "dpr_combat"
    label = current_location_label(context)
    if not label:
        return "no_location"
    # Repeat visits are paced by the cooldown, not by a permanent lock on a
    # location; the caller's change-trigger already prevents same-turn repeats.
    last = context.get(_LOCATION_STATE_KEY) or {}
    try:
        since = int(context.get("turn_count") or 0) - int(last.get("turn"))
    except (TypeError, ValueError):
        since = None
    if since is not None and since < ENCOUNTER_COOLDOWN_TURNS:
        return "cooldown"
    return None


def try_schedule_encounter(context: Dict[str, Any]) -> Dict[str, Any]:
    """Occupancy check for this turn. Returns a diagnostics dict.

    Occupancy fires when the *site* changes — entering a building or district —
    not when the player walks between sibling rooms inside it.
    """
    label = current_location_label(context)
    index = _location_index(context)
    current_site = site_key(label, index)
    previous_raw = context.get(_LAST_SEEN_KEY)
    # Coerce leftover scene labels from older saves through the same tree.
    previous_site = site_key(str(previous_raw), index) if previous_raw not in (None, "") else None

    if not label:
        return {"applied": False, "reason": "no_location"}
    if previous_site is not None and previous_site == current_site:
        return {"applied": False, "reason": "same_site", "site": current_site}

    blocker = encounter_blocker(context)
    if blocker:
        return {"applied": False, "reason": blocker}

    occupants = find_occupants(context)
    if not occupants:
        context[_LAST_SEEN_KEY] = current_site
        return {"applied": False, "reason": "no_authored_occupants", "location": label}

    pending = _commit_arrival(context, occupants, reason="occupancy")
    if not pending:
        return {"applied": False, "reason": "roster_inject_failed", "location": label}
    context[_LAST_SEEN_KEY] = current_site
    return {"applied": True, "reason": "occupancy", "location": label, "names": pending["names"]}


def force_encounter(context: Dict[str, Any], hint: str = "") -> Dict[str, Any]:
    """Debug entry point for ``/encounter``: skip the cooldown, keep the rules.

    Still authored-only — with nobody on the roster placed here, nothing happens.
    """
    label = current_location_label(context)
    index = _location_index(context)
    if not label:
        return {"applied": False, "reason": "no_location"}
    if not encounters_enabled(context):
        return {"applied": False, "reason": "systems_encounters_off"}

    occupants = find_occupants(context, hint=hint or "")
    if not occupants:
        return {"applied": False, "reason": "no_authored_occupants", "location": label}

    pending = _commit_arrival(context, occupants, reason="forced")
    if not pending:
        return {"applied": False, "reason": "roster_inject_failed", "location": label}
    context[_LAST_SEEN_KEY] = site_key(label, index)
    return {"applied": True, "reason": "forced", "location": label, "names": pending["names"]}


def pending_encounter_directive(context: Dict[str, Any]) -> str:
    """Narrator instruction for an arrival Python has already committed."""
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
