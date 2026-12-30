"""Occupancy encounters — authored cast who belong at the current site."""

from __future__ import annotations

import copy
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

from engine.location import (
    belongs_at_site,
    location_index_from_context,
    loose_location_key as _loose,
    same_site,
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
# Display names the player asked to bring on a beat that did not change site.
# Held until the next committed site change. A leave-behind line removes a name.
PENDING_BROUGHT = "_pending_brought_names"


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


def _is_available(record: Dict[str, Any], context: Dict[str, Any]) -> bool:
    from engine.presence.carried import is_dead_away

    if not isinstance(record, dict) or is_dead_away(context, record):
        return False
    if str(record.get("type") or "").strip().lower() == "persona":
        return False
    if record.get("dead") or record.get("is_dead"):
        return False
    return True


def _left_behind_whereabouts(context: Dict[str, Any]) -> Dict[str, str]:
    """Roster key -> where somebody the player brought and left behind is now.

    That is the place they were left, until the story records another one. It
    stands in for the home and work places on their card.
    """
    from engine.presence.carried import CARRIED_SHEETS_KEY, was_left_behind

    if not context.get(CARRIED_SHEETS_KEY):
        return {}
    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) or {}
    left = {
        str(key): str(record.get("name") or key).strip()
        for key, record in roster.items()
        if was_left_behind(context, record)
    }
    if not left:
        return {}
    try:
        from engine.location import build_roster_location_map

        live = build_roster_location_map(sm, context) or {}
    except Exception:
        return {}
    return {key: live[name] for key, name in left.items() if live.get(name)}


def _is_found_at(context: Dict[str, Any], key: str, label: str) -> bool:
    """True when their card puts them there, or they were left there and have not moved since."""
    record = (getattr(context.get("state_manager"), "characters", None) or {}).get(key)
    if not isinstance(record, dict):
        return False
    index = _location_index(context)
    left = _left_behind_whereabouts(context)
    return belongs_at_site(left[key], label, index) if key in left else _authored_belongs_at_site(record, label, index)


def line_destination_workers(context: Dict[str, Any]) -> List[Tuple[str, str]]:
    """People who work at the site this line names and are not in the scene yet.

    ``(roster_key, display_name)``. Empty when the line names no other authored
    site, or encounters are off. They are not on the roster until a place tag
    commits that site.
    """
    if not isinstance(context, dict) or not encounters_enabled(context):
        return []
    from engine.location.tree import authored_place_named_against

    held = current_location_label(context)
    index = _location_index(context)
    line = str(context.get("_turn_user_input") or context.get("user_input") or "")
    named = authored_place_named_against(line, held, index)
    if not named:
        return []
    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) or {}
    if not isinstance(roster, dict):
        return []
    whereabouts = _left_behind_whereabouts(context)
    found: List[Tuple[str, str]] = []
    for key, record in roster.items():
        if not _is_available(record, context):
            continue
        if is_entity_in_active_scene(key, context):
            continue
        if str(key) in whereabouts:
            if not belongs_at_site(whereabouts[str(key)], named, index):
                continue
        elif not _authored_belongs_at_site(record, named, index):
            continue
        display = str(record.get("name") or key).strip()
        if display:
            found.append((str(key), display))
    found.sort(key=lambda pair: pair[1].lower())
    return found


def list_eligible_occupants(
    context: Dict[str, Any],
    *,
    hint: str = "",
    exclude_names: Optional[set] = None,
) -> List[Tuple[str, str, Dict[str, Any]]]:
    """``(roster_key, display_name, world_record)`` for off-scene world cast.

    Home/work/location authored fields do **not** gate arrival — those are for
    restore-on-drop and off-stage randomness. Live-at-site is recorded on the
    record as ``_occupancy_live_here`` for priority + chance boost.
    """
    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) or {}
    scene = current_location_label(context)
    if not roster or not scene:
        return []
    index = _location_index(context)
    excluded = {
        str(n or "").strip().lower()
        for n in (exclude_names or set())
        if str(n or "").strip()
    }

    live_locations: Dict[str, str] = {}
    try:
        from engine.location import build_roster_location_map

        live_locations = build_roster_location_map(sm, context) or {}
    except Exception:
        live_locations = {}

    needle = _loose(hint)
    from engine.presence.carried import was_sent_away

    whereabouts = _left_behind_whereabouts(context)
    found: List[Tuple[str, str, Dict[str, Any]]] = []
    for key, record in roster.items():
        if not _is_available(record, context):
            continue
        display = str(record.get("name") or key).strip()
        if not display:
            continue
        if display.lower() in excluded:
            continue
        if is_entity_in_active_scene(key, context):
            continue
        if not needle and was_sent_away(context, record):
            continue
        if needle and needle not in _loose(display) and needle not in _loose(
            " ".join(str(t) for t in (record.get("tags") or []))
        ):
            continue
        live = live_locations.get(display) or live_locations.get(display.lower())
        # Preferential chance when already "there" via live stamp or authored
        # whereabouts — not an eligibility gate (barge-in still allowed).
        live_here = bool(live and belongs_at_site(live, scene, index)) or _authored_belongs_at_site(
            record if isinstance(record, dict) else {}, scene, index
        )
        waits_here = False
        if str(key) in whereabouts:
            waits_here = live_here = belongs_at_site(whereabouts[str(key)], scene, index)
            if not waits_here and not needle:
                continue
        row = dict(record) if isinstance(record, dict) else {}
        row["_occupancy_live_here"] = live_here
        row["_occupancy_waits_here"] = waits_here
        found.append((str(key), display, row))

    return found


def _occupancy_priority(record: Dict[str, Any]) -> int:
    pri = encounter_priority_from_record(record)
    if record.get("_occupancy_live_here"):
        pri += 100
    if record.get("_occupancy_waits_here"):
        pri += 100
    return pri


def _occupancy_arrival_chance(record: Dict[str, Any]) -> float:
    """Per-card chance: locals default on; off-site barge-in is opt-in.

    Authored home/work do not gate *eligibility*, but unmarked cards only
    auto-arrive when ``_occupancy_live_here``. Set ``encounter_chance`` to mint
    a wanderer who can show up elsewhere.
    """
    if record.get("_occupancy_waits_here"):
        return 1.0
    live_here = bool(record.get("_occupancy_live_here"))
    return encounter_chance_from_record(record, live_here=live_here)


def find_occupants(
    context: Dict[str, Any],
    *,
    hint: str = "",
    limit: Optional[int] = None,
    skip_chance: bool = False,
    exclude_names: Optional[set] = None,
) -> List[Tuple[str, str]]:
    """Off-scene roster characters selected for inject (chance, priority, cap)."""
    scene = current_location_label(context)
    index = _location_index(context)
    site = site_key(scene, index) if scene else ""
    cap = encounter_max_arrivals(context) if limit is None else max(0, int(limit))

    eligible = list_eligible_occupants(context, hint=hint, exclude_names=exclude_names)
    if not eligible:
        return []

    rolled_in: List[Tuple[str, str, int]] = []
    for key, display, record in eligible:
        if not skip_chance:
            p = _occupancy_arrival_chance(record)
            if not roll_encounter(key, context, site, p):
                continue
        pri = _occupancy_priority(record)
        rolled_in.append((key, display, pri))

    rolled_in.sort(key=lambda row: (-row[2], row[1].lower()))
    return [(k, d) for k, d, _ in rolled_in[:cap]]


def find_occupants_with_meta(
    context: Dict[str, Any],
    *,
    hint: str = "",
    skip_chance: bool = False,
    exclude_names: Optional[set] = None,
) -> Dict[str, Any]:
    """Diagnostics helper: eligible names, rolled in/out, final selection."""
    scene = current_location_label(context)
    index = _location_index(context)
    site = site_key(scene, index) if scene else ""
    cap = encounter_max_arrivals(context)

    eligible = list_eligible_occupants(context, hint=hint, exclude_names=exclude_names)
    eligible_names = [d for _, d, _ in eligible]

    rolled_in: List[str] = []
    rolled_out: List[str] = []
    selected_rows: List[Tuple[str, str, int]] = []

    for key, display, record in eligible:
        if skip_chance:
            pri = _occupancy_priority(record)
            selected_rows.append((key, display, pri))
            rolled_in.append(display)
            continue
        p = _occupancy_arrival_chance(record)
        if roll_encounter(key, context, site, p):
            pri = _occupancy_priority(record)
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
    from engine.memory_store import (
        ensure_memory_event_id,
        get_entity_id_by_name,
        set_attribute,
        world_id_from_context,
    )

    try:
        wid = world_id_from_context(context)
    except ValueError:
        return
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


def _roster_removal_snapshot(context: Dict[str, Any]) -> Dict[str, Any]:
    from engine.presence.carried import CARRIED_SHEETS_KEY

    carried = context.get(CARRIED_SHEETS_KEY)
    return {
        "characters": copy.deepcopy(context.get("characters")),
        "had_characters": "characters" in context,
        "carried": copy.deepcopy(carried) if isinstance(carried, dict) else None,
        "had_carried": CARRIED_SHEETS_KEY in context,
    }


def _restore_roster_removal_snapshot(context: Dict[str, Any], snap: Dict[str, Any]) -> None:
    from engine.presence.carried import CARRIED_SHEETS_KEY

    if snap.get("had_characters"):
        context["characters"] = snap.get("characters")
    else:
        context.pop("characters", None)
    if snap.get("had_carried"):
        context[CARRIED_SHEETS_KEY] = snap.get("carried")
    else:
        context.pop(CARRIED_SHEETS_KEY, None)


def _remove_with_recorded_location(
    context: Dict[str, Any],
    key: str,
    name: str,
    restore_label: str,
) -> Optional[str]:
    """Take someone off the scene only when their off-scene location is recorded.

    A failed location write puts the roster back. The previous cast stays.
    """
    label = str(restore_label or "").strip()
    snap = _roster_removal_snapshot(context) if label else None
    ok, shown = remove_entity_from_active_scene(key or name, context)
    if not ok:
        return None
    shown_name = str(shown or name)
    if not label:
        return shown_name
    try:
        _restore_leaver_location(context, shown_name, label)
    except Exception:
        if snap is not None:
            _restore_roster_removal_snapshot(context, snap)
        logger.exception(
            "left %s in the scene because %s could not be recorded",
            shown_name,
            label,
        )
        return None
    return shown_name


def drop_old_site_occupants(
    context: Dict[str, Any],
    departed_label: str,
    *,
    user_input: str = "",
    keep_names: Optional[set] = None,
    extra_keep: Optional[set] = None,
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
    ui = str(user_input or context.get("_turn_user_input") or "")
    keep = {str(n or "").strip().lower() for n in (keep_names or set()) if str(n or "").strip()}
    if not keep:
        keep = build_travel_keep_names(
            context,
            new_label=str(context.get("scene") or "").strip(),
            applied_ops=None,
            user_input=ui,
        )
    for token in extra_keep or set():
        shown = str(token or "").strip().lower()
        if shown:
            keep.add(shown)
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
        if name.strip().lower() in keep or roster_key in keep:
            continue
        record = world_roster.get(key) if key else None
        if not isinstance(record, dict):
            record = {}
        raw_origin = str(char.get("_presence_origin") or "").strip().lower()
        injected = bool(inject_keys) and roster_key in inject_keys
        # Inject keys and explicit occupancy locals leave with the site.
        # Missing origin stays a companion here; sync_cast infers occupancy
        # for authored locals of the departed site.
        if not injected and raw_origin != "occupancy":
            continue
        restore_label = _authored_whereabouts(record) if record else ""
        shown_name = _remove_with_recorded_location(
            context, key or name, name, restore_label
        )
        if not shown_name:
            continue
        departed.append(shown_name)
    return departed


_CO_TRAVEL_RE = re.compile(
    r"(?ix)\b(?:with|and)\s+([A-Za-z][\w\s'.\-]{0,40}?)(?:\s*,|\s+and\s+|\s+to\b|\s+head\b|\s+go\b|\W*$)"
)

# "with Name" is a companion only when a motion verb governs that "with":
# "head out with", "leave with", "walk to the chapel with", "come with Name".
# A later predicate ("and talk with", "agree with") is not part of the
# motion phrase. An instrument ("with Name's knife") is not a person.
# "take along" is named without "with".
_TRAVEL_WITH_STOP = (
    r"and|but|then|or|while|because|"
    r"agree|agrees|agreeing|disagree|disagrees|disagreeing|"
    r"talk|talks|talking|speak|speaks|speaking|"
    r"chat|chats|chatting|argue|argues|arguing|"
    r"discuss|discusses|discussing|"
    r"deal|deals|dealing|meet|meets|meeting|"
    r"sit|sits|sitting|stay|stays|staying|"
    r"stand|stands|standing|help|helps|helping|"
    r"fight|fights|fighting|cut|cuts|cutting|"
    r"share|shares|sharing|work|works|working"
)
_TRAVEL_PLACE_WORD = (
    rf"(?!(?:{_TRAVEL_WITH_STOP})\b)[A-Za-z][\w'-]*"
)
_TRAVEL_WITH_PREFIX = (
    r"\b(?:come|comes|coming|"
    r"head|heads|heading|"
    r"leave|leaves|leaving|"
    r"walk|walks|walking|"
    r"go|goes|going|"
    r"travel|travels|traveling|travelling|"
    r"depart|departs|departing|"
    r"ride|rides|riding|"
    r"run|runs|running|"
    r"follow|follows|following|"
    r"escort|escorts|escorting|"
    r"accompany|accompanies|accompanying|"
    r"lead|leads|leading|"
    r"return|returns|returning|"
    r"move|moves|moving|"
    r"march|marches|marching|"
    r"take|takes|taking)\b"
    r"(?:\s+(?:out|off|along|back|away|over|down|up))?"
    r"(?:"
    r"\s+(?:to|toward|towards|into|onto|from|through|past|across|over|for)"
    rf"\s+(?:(?:the|a|an)\s+)?{_TRAVEL_PLACE_WORD}"
    rf"(?:\s+{_TRAVEL_PLACE_WORD}){{0,5}}"
    r"|"
    # "leave the Crossing Gate with Mira" — bare place, no destination preposition.
    rf"\s+(?:(?:the|a|an)\s+)?{_TRAVEL_PLACE_WORD}"
    rf"(?:\s+{_TRAVEL_PLACE_WORD}){{0,5}}"
    r")?"
    r"\s*,?\s+with\s+"
)
_TRAVEL_WITH_AT_END_RE = re.compile(_TRAVEL_WITH_PREFIX + r"\Z", re.IGNORECASE)


def _with_span_is_travel(blob: str, name_start: int) -> bool:
    """True when ``blob[:name_start]`` ends in a motion verb's ``with``."""
    if name_start <= 0 or name_start > len(blob):
        return False
    return _TRAVEL_WITH_AT_END_RE.search(blob[:name_start]) is not None


def _travel_companion_names(user_input: str, context: Dict[str, Any]) -> set[str]:
    from engine.context import is_session_player

    blob = str(user_input or "").strip()
    if not blob:
        return set()
    roster = {
        str(c.get("name") or "").strip().lower()
        for c in (context.get("characters") or [])
        if isinstance(c, dict)
        and str(c.get("name") or "").strip()
        and not is_session_player(c, context)
    }
    found: set[str] = set()
    for m in _CO_TRAVEL_RE.finditer(blob):
        if blob[m.start() : m.start() + 4].lower().startswith("with"):
            if not _with_span_is_travel(blob, m.start(1)):
                continue
        fragment = str(m.group(1) or "").strip().lower()
        for name in roster:
            if name in fragment or fragment in name:
                found.add(name)

    def _line_brings(token: str) -> bool:
        esc = re.escape(token)
        if re.search(rf"(?ix)\b{esc}\s+and\s+i\b", blob):
            return True
        if re.search(rf"(?ix)\bi\s+and\s+{esc}\b", blob):
            return True
        if re.search(rf"(?ix)\bbring(?:s|ing)?\s+{esc}\b", blob):
            return True
        if re.search(rf"(?ix)\btake(?:s|ing)?\s+{esc}\s+along\b", blob):
            return True
        if re.search(rf"(?ix)\btake(?:s|ing)?\s+along\s+{esc}\b(?!['’])", blob):
            return True
        if re.search(
            rf"(?i){_TRAVEL_WITH_PREFIX}{esc}\b(?!['’])",
            blob,
        ):
            return True
        # "Kesh, come with us" addresses the last word of a longer display name.
        if re.search(rf"(?ix)\b{esc}\s*,?\s+come\s+with\b", blob):
            return True
        return False

    for name in roster:
        tokens = [name]
        parts = [part for part in name.split() if part]
        if parts and parts[0].lower() != name:
            tokens.append(parts[0].lower())
        if parts and parts[-1].lower() not in {name, parts[0].lower()}:
            tokens.append(parts[-1].lower())
        if any(_line_brings(token) for token in tokens):
            found.add(name)
    return found


def pending_brought_names(context: Dict[str, Any]) -> set[str]:
    """Lowercase display names still waiting from a bring that has not traveled."""
    if not isinstance(context, dict):
        return set()
    raw = context.get(PENDING_BROUGHT)
    if not isinstance(raw, list):
        return set()
    return {str(name).strip().lower() for name in raw if str(name).strip()}


def names_brought_for_travel(context: Dict[str, Any], user_input: str = "") -> set[str]:
    """Who the player asked to bring on this line, plus a bring still waiting.

    A line that leaves someone behind removes that name from both.
    """
    if not isinstance(context, dict):
        return set()
    ui = str(
        user_input or context.get("_turn_user_input") or context.get("user_input") or ""
    )
    brought = set(_travel_companion_names(ui, context))
    brought |= pending_brought_names(context)
    brought -= _left_behind_names(ui, context)
    return brought


def remember_pending_brought(context: Dict[str, Any]) -> None:
    """Hold a bring across beats that did not change the site."""
    if not isinstance(context, dict):
        return
    ui = str(context.get("_turn_user_input") or context.get("user_input") or "")
    pending = pending_brought_names(context)
    pending -= _left_behind_names(ui, context)
    pending |= _travel_companion_names(ui, context)
    pending -= _left_behind_names(ui, context)
    if pending:
        context[PENDING_BROUGHT] = sorted(pending)
    else:
        context.pop(PENDING_BROUGHT, None)


def clear_pending_brought(context: Dict[str, Any]) -> None:
    """A committed site change spends the held bring."""
    if isinstance(context, dict):
        context.pop(PENDING_BROUGHT, None)


def without_unasked_departed_locals(
    context: Dict[str, Any],
    names: List[str],
    *,
    going_to: str = "",
) -> List[str]:
    """Drop occupancy and spawn locals of the open site unless the player brought them.

    A bring from an earlier beat that did not change the site still counts.
    Session companions stay on the list. Someone who is not already in the scene
    stays on the list for the present check to accept or refuse, except a local
    of the open site who has nothing to do with the place the player goes to.
    """
    if not isinstance(context, dict):
        return [str(n).strip() for n in (names or []) if str(n or "").strip()]
    ui = str(context.get("_turn_user_input") or context.get("user_input") or "")
    brought = names_brought_for_travel(context, ui)
    site = str(context.get("scene") or "").strip()
    from engine.context import get_active_character

    kept: List[str] = []
    for raw in names or []:
        name = " ".join(str(raw or "").split())
        if not name or name.lower() == "none":
            continue
        row = get_active_character(context, name)
        if not isinstance(row, dict):
            key = resolve_world_entity_key(name, context)
            if key:
                row = get_active_character(context, key)
        if not isinstance(row, dict):
            from engine.presence.narrator_cast import _player_named_display

            if not (
                going_to
                and key
                and _is_found_at(context, key, site)
                and not _is_found_at(context, key, going_to)
                and not _player_named_display(context, name)
            ):
                kept.append(name)
            continue
        shown = str(row.get("name") or name).strip()
        if shown.lower() in brought:
            kept.append(name)
            continue
        key = str(
            row.get("character_id") or row.get("char_key") or ""
        ).strip()
        world_key = resolve_world_entity_key(key or shown, context) or key
        origin = _presence_origin(
            row,
            site=site,
            context=context,
            world_key=world_key,
        )
        if origin in ("occupancy", "spawn"):
            continue
        kept.append(name)
    return kept


def _world_record_for_row(
    context: Dict[str, Any],
    row: Any,
    *,
    world_key: str = "",
) -> Dict[str, Any]:
    sm = context.get("state_manager") if isinstance(context, dict) else None
    roster = getattr(sm, "characters", None) or {}
    if not isinstance(roster, dict):
        return row if isinstance(row, dict) else {}
    key = str(world_key or "").strip()
    if not key and isinstance(row, dict):
        key = str(
            row.get("character_id") or row.get("char_key") or row.get("name") or ""
        ).strip()
        key = resolve_world_entity_key(key, context) or key
    record = roster.get(key) if key else None
    if isinstance(record, dict):
        return record
    shown = str((row or {}).get("name") or "").strip() if isinstance(row, dict) else ""
    if shown:
        resolved = resolve_world_entity_key(shown, context)
        record = roster.get(resolved) if resolved else None
        if isinstance(record, dict):
            return record
    return row if isinstance(row, dict) else {}


def _presence_origin(
    row: Any,
    *,
    site: str = "",
    context: Optional[Dict[str, Any]] = None,
    world_key: str = "",
) -> str:
    """How this NPC entered the live cast.

    Explicit occupancy/spawn/session win. A missing flag on someone whose
    authored whereabouts belong at ``site`` is a local, not a traveling companion.
    """
    raw = (
        str((row or {}).get("_presence_origin") or "").strip().lower()
        if isinstance(row, dict)
        else ""
    )
    if raw in ("spawn", "occupancy", "session"):
        return raw
    site_label = str(site or "").strip()
    if site_label and isinstance(context, dict):
        record = _world_record_for_row(context, row, world_key=world_key)
        index = _location_index(context)
        if _authored_belongs_at_site(record, site_label, index):
            return "occupancy"
    return "session"


def _left_behind_names(user_input: str, context: Dict[str, Any]) -> set[str]:
    """Roster names the player line explicitly leaves at the old site."""
    from engine.context import is_session_player

    blob = str(user_input or "").strip()
    if not blob:
        return set()
    roster = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict)
        and str(c.get("name") or "").strip()
        and not is_session_player(c, context)
    ]
    found: set[str] = set()
    for name in roster:
        tokens = [name]
        parts = [part for part in name.split() if part]
        if parts and parts[0].lower() != name.lower():
            tokens.append(parts[0])
        if parts and parts[-1].lower() not in {name.lower(), parts[0].lower()}:
            tokens.append(parts[-1])
        for token in tokens:
            esc = re.escape(token)
            if re.search(rf"(?ix)\b(?:leave|leaving|left)(?:\s+behind)?\s+{esc}\b", blob):
                found.add(name.lower())
            elif re.search(rf"(?ix)\bwithout\s+{esc}\b", blob):
                found.add(name.lower())
            elif re.search(rf"(?ix)\b{esc}\s+stays?\b", blob):
                found.add(name.lower())
            elif re.search(rf"(?ix)\b{esc}\s*,?\s+hold\s+the\s+room\b", blob):
                found.add(name.lower())
    return found


def _locations_elsewhere(
    context: Dict[str, Any],
    applied_ops: Optional[List[Dict[str, Any]]],
    *,
    dest: str,
    index: Dict[str, Dict[str, Any]],
) -> Dict[str, str]:
    """Lowercase names the extract placed on a different macro site."""
    from engine.context import get_active_character, is_session_player

    out: Dict[str, str] = {}
    for op in applied_ops or []:
        if not isinstance(op, dict):
            continue
        if str(op.get("type") or "").strip().lower() != "attribute":
            continue
        if str(op.get("attribute") or "").strip() != "location.current":
            continue
        entity_name = str(op.get("entity") or "").strip()
        loc = str(op.get("new_value") or "").strip()
        if not entity_name or not loc or not dest or same_site(loc, dest, index):
            continue
        char = get_active_character(context, entity_name)
        if char and is_session_player(char, context):
            continue
        shown = str((char or {}).get("name") or entity_name).strip().lower()
        if shown:
            out[shown] = loc
    return out


def _undo_companion_stamp(
    row: Dict[str, Any],
    inline_undo: tuple,
    origin_undo: Optional[tuple],
) -> None:
    kind = inline_undo[0]
    if kind == "dict":
        _loc, had_current, previous_current = inline_undo[1], inline_undo[2], inline_undo[3]
        if had_current:
            _loc["current"] = previous_current
        else:
            _loc.pop("current", None)
    elif inline_undo[1]:
        row["location"] = inline_undo[2]
    else:
        row.pop("location", None)
    if origin_undo is None:
        return
    had_origin, previous_origin = origin_undo
    if had_origin:
        row["_presence_origin"] = previous_origin
    else:
        row.pop("_presence_origin", None)


def _stamp_companion_location(
    context: Dict[str, Any],
    row: Dict[str, Any],
    label: str,
    *,
    promote_session: bool = False,
) -> None:
    shown = str(row.get("name") or "").strip()
    loc = row.get("location")
    if isinstance(loc, dict):
        inline_undo = ("dict", loc, "current" in loc, loc.get("current"))
        loc["current"] = label
    else:
        inline_undo = ("replace", "location" in row, row.get("location"))
        row["location"] = {"current": label}
    origin_undo = None
    if promote_session:
        origin_undo = ("_presence_origin" in row, row.get("_presence_origin"))
        row["_presence_origin"] = "session"
    if not shown:
        return
    try:
        _restore_leaver_location(context, shown, label)
    except Exception:
        _undo_companion_stamp(row, inline_undo, origin_undo)
        logger.exception("companion location stamp failed for %s", shown)
        return


def _roster_npc_candidates(context: Dict[str, Any]) -> List[tuple[str, str]]:
    from engine.context import is_session_player

    out: List[tuple[str, str]] = []
    for row in context.get("characters") or []:
        if not isinstance(row, dict):
            continue
        if is_session_player(row, context):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        key = str(
            row.get("character_id") or row.get("char_key") or row.get("name") or ""
        ).strip()
        world_key = resolve_world_entity_key(key, context) or key
        out.append((name, world_key))
    return out


def build_travel_keep_names(
    context: Dict[str, Any],
    *,
    new_label: str,
    applied_ops: Optional[List[Dict[str, Any]]] = None,
    user_input: str = "",
) -> set[str]:
    """Lowercase display names that stay on the cast after a macro site change."""
    keep = names_brought_for_travel(context, user_input)
    index = _location_index(context)
    dest = str(new_label or "").strip()
    from engine.context import get_active_character, is_session_player

    for op in applied_ops or []:
        if not isinstance(op, dict):
            continue
        op_type = str(op.get("type") or "").strip().lower()
        if op_type == "spawn_entity":
            shown = str(op.get("spawned_name") or "").strip().lower()
            if shown:
                keep.add(shown)
            continue
        if op_type != "attribute":
            continue
        if str(op.get("attribute") or "").strip() != "location.current":
            continue
        entity_name = str(op.get("entity") or "").strip()
        if not entity_name:
            continue
        char = get_active_character(context, entity_name)
        if char and is_session_player(char, context):
            continue
        loc = str(op.get("new_value") or "").strip()
        if not loc or not dest or not same_site(loc, dest, index):
            continue
        shown = str((char or {}).get("name") or entity_name).strip().lower()
        if shown:
            keep.add(shown)
    return keep


def _cast_drop_restore_label(
    record: Any,
    departed_label: str,
    index: Dict[str, Dict[str, Any]],
) -> str:
    """Authored home/work when it is the site they left; otherwise that site itself."""
    departed = str(departed_label or "").strip()
    if isinstance(record, dict):
        authored = _authored_whereabouts(record)
        if authored and departed and belongs_at_site(authored, departed, index):
            return authored
    return departed


def _narrator_company_keys(
    context: Dict[str, Any],
    names: List[str],
) -> set[str]:
    """Display names and roster keys the narrator listed as traveling."""
    from engine.presence.roster import resolve_world_entity_key

    tokens: set[str] = set()
    for raw in names or []:
        name = " ".join(str(raw or "").split())
        if not name or name.lower() == "none":
            continue
        tokens.add(name.lower())
        key = resolve_world_entity_key(name, context)
        if key:
            tokens.add(str(key).strip().lower())
    return tokens


def sync_cast_on_player_site_change(
    context: Dict[str, Any],
    *,
    previous: str,
    new_label: str,
    applied_ops: Optional[List[Dict[str, Any]]] = None,
    user_input: str = "",
    narrator_keep: Optional[List[str]] = None,
    extra_keep: Optional[List[str]] = None,
) -> List[str]:
    """Keep people already traveling with the player across a macro site change.

    A missing ``location.current`` is not a departure. Occupancy locals and
    characters added at the site being left stay behind unless the line or the
    extract brings them. Interior ``same_site`` moves are a no-op.

    ``narrator_keep`` (including an empty list) is the only travel set for a
    narrator macro move. Session origin and player-line co-travel do not add
    anyone. ``None`` keeps the analyst / slash / ensure rule.
    """
    previous = str(previous or "").strip()
    new_label = str(new_label or "").strip()
    if not isinstance(context, dict) or not previous or not new_label:
        return []
    index = _location_index(context)
    if same_site(previous, new_label, index):
        return []
    ui = str(user_input or context.get("_turn_user_input") or "")
    narrator_owned = narrator_keep is not None
    if narrator_owned:
        keep = _narrator_company_keys(context, list(narrator_keep or []))
        left_by_line: set[str] = set()
        elsewhere: Dict[str, str] = {}
    else:
        keep = build_travel_keep_names(
            context,
            new_label=new_label,
            applied_ops=applied_ops,
            user_input=ui,
        )
        left_by_line = _left_behind_names(ui, context)
        elsewhere = _locations_elsewhere(
            context, applied_ops, dest=new_label, index=index
        )
        if extra_keep:
            keep |= _narrator_company_keys(context, list(extra_keep))
    from engine.context import get_active_character

    sm = context.get("state_manager")
    world_roster = getattr(sm, "characters", None) or {}
    removed: List[str] = []
    for name, key in _roster_npc_candidates(context):
        low = name.strip().lower()
        row = get_active_character(context, name)
        origin = _presence_origin(
            row if isinstance(row, dict) else {},
            site=previous,
            context=context,
            world_key=key,
        )
        if low in elsewhere:
            restore = elsewhere[low]
        elif low in left_by_line:
            record = world_roster.get(key) if key else None
            restore = _cast_drop_restore_label(
                record if isinstance(record, dict) else {},
                previous,
                index,
            )
        elif low in keep or (
            narrator_owned and str(key or "").strip().lower() in keep
        ):
            if isinstance(row, dict):
                _stamp_companion_location(
                    context, row, new_label, promote_session=True
                )
            continue
        elif origin == "session" and not narrator_owned:
            if isinstance(row, dict):
                _stamp_companion_location(context, row, new_label)
            continue
        else:
            record = world_roster.get(key) if key else None
            restore = _cast_drop_restore_label(
                record if isinstance(record, dict) else {},
                previous,
                index,
            )
        shown_name = _remove_with_recorded_location(context, key or name, name, restore)
        if not shown_name:
            continue
        if origin in ("session", "spawn") and isinstance(row, dict):
            from engine.presence.carried import note_left_behind

            note_left_behind(context, row, companion=origin == "session")
        removed.append(shown_name)
    return removed


def drop_cast_left_behind_on_player_travel(
    context: Dict[str, Any],
    departed_label: str,
    *,
    user_input: str = "",
    narration: str = "",
) -> List[str]:
    """After a macro site commit, drop NPCs not traveling with the player."""
    del narration
    departed_label = str(departed_label or "").strip()
    if not isinstance(context, dict) or not departed_label:
        return []
    return sync_cast_on_player_site_change(
        context,
        previous=departed_label,
        new_label=str(context.get("scene") or "").strip(),
        applied_ops=None,
        user_input=str(user_input or context.get("_turn_user_input") or ""),
    )


def drop_locals_before_site_transfer(
    context: Dict[str, Any],
    *,
    user_input: str = "",
    narration: str = "",
) -> List[str]:
    """A player line does not drop locals. Scene commit does that."""
    del context, user_input, narration
    return []


def _commit_arrival(
    context: Dict[str, Any],
    occupants: List[Tuple[str, str]],
    *,
    reason: str,
) -> Optional[Dict[str, Any]]:
    arrived: List[str] = []
    ids: List[str] = []
    allowed = context.setdefault("_turn_allowed_spawns", [])
    locals_in: List[str] = []
    for key, display in occupants:
        ok, name = add_entity_to_active_scene(key, context, origin="occupancy")
        if ok:
            shown = str(name or display)
            arrived.append(shown)
            ids.append(key)
            if context["characters"][-1].get("_presence_origin") == "occupancy":
                locals_in.append(key)
            for token in (key, display, shown):
                low = str(token or "").strip().lower()
                if low and low not in allowed:
                    allowed.append(low)
    if not arrived:
        return None

    inject_list = context.setdefault(_SITE_LOCAL_INJECT_KEYS, [])
    if isinstance(inject_list, list):
        seen = {str(x or "").strip().lower() for x in inject_list if str(x or "").strip()}
        for key in locals_in:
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


def _offer_occupants(context: Dict[str, Any], occupants: List[Tuple[str, str]]) -> List[str]:
    """Remember who may be met here for as long as the player stays. Nobody enters the scene by it."""
    label = current_location_label(context)
    context[_LOCATION_STATE_KEY] = {
        "location": label,
        "site": site_key(label, _location_index(context)),
        "turn": int(context.get("turn_count") or 0),
        "ids": [key for key, _name in occupants],
    }
    return [name for _key, name in occupants]


def may_be_met_here(context: Dict[str, Any]) -> List[Tuple[str, str]]:
    """``(roster_key, display_name)`` of people the narrator may bring in at this place."""
    state = context.get(_LOCATION_STATE_KEY) if isinstance(context, dict) else None
    ids = state.get("ids") if isinstance(state, dict) else None
    if not ids or not encounters_enabled(context):
        return []
    if state.get("site") != site_key(current_location_label(context), _location_index(context)):
        return []
    from engine.presence.narrator_cast import kept_out_by_player

    roster = getattr(context.get("state_manager"), "characters", None) or {}
    found: List[Tuple[str, str]] = []
    for key in ids:
        record = roster.get(key)
        if not _is_available(record, context) or is_entity_in_active_scene(key, context):
            continue
        name = str(record.get("name") or key).strip()
        if name and not kept_out_by_player(context, key, name):
            found.append((str(key), name))
    return found


def who_may_speak(context: Dict[str, Any], reply: str = "") -> List[Dict[str, Any]]:
    """The cast, and everybody this reply can bring in: listed in it, or met where it takes place.

    Who really joined is settled when the reply is applied. Anyone else's lines go then.
    """
    from engine.location.narrator_scene import present_names_from_raw_response, scene_label_from_raw_response
    from engine.presence.roster import resolve_world_entity_key

    cast = [row for row in context.get("characters") or [] if isinstance(row, dict)]
    roster = getattr(context.get("state_manager"), "characters", None) or {}
    if not isinstance(roster, dict) or not roster:
        return cast
    keys = [key for key, _name in may_be_met_here(context)]
    keys += [resolve_world_entity_key(name, context) for name in present_names_from_raw_response(reply)]
    going_to = scene_label_from_raw_response(reply)
    if going_to and encounters_enabled(context):
        keys += [
            key for key, record in roster.items()
            if _is_available(record, context) and _is_found_at(context, key, going_to)
        ]
    extra = [
        roster[key]
        for key in dict.fromkeys(filter(None, keys))
        if isinstance(roster.get(key), dict) and not is_entity_in_active_scene(key, context)
    ]
    return cast + extra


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


def try_schedule_encounter(
    context: Dict[str, Any],
    *,
    exclude_names: Optional[set] = None,
    allow_names: Optional[set] = None,
) -> Dict[str, Any]:
    """On a new site: who left with the old one, and who the narrator may bring in here.

    The narrator decides who is there. This only keeps the names for ``<now>``.
    """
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
        departed = drop_old_site_occupants(
            context,
            str(previous_raw),
            keep_names=allow_names,
        )

    blocker = encounter_blocker(context)
    if blocker:
        out = {"applied": False, "reason": blocker}
        if departed:
            out["departed"] = departed
        return out

    exclude = {str(n).strip().lower() for n in departed if str(n).strip()}
    for n in exclude_names or set():
        low = str(n or "").strip().lower()
        if low:
            exclude.add(low)
    meta = find_occupants_with_meta(context, exclude_names=exclude)
    occupants = meta["selected"]
    present_filtered = False
    if allow_names is not None:
        allowed = {str(n).strip().lower() for n in allow_names if str(n).strip()}
        kept = [
            pair
            for pair in occupants
            if str(pair[0]).strip().lower() in allowed
            or str(pair[1]).strip().lower() in allowed
        ]
        present_filtered = len(kept) != len(occupants)
        occupants = kept
    out_base = {
        "eligible": meta.get("eligible") or [],
        "rolled_in": meta.get("rolled_in") or [],
        "rolled_out": meta.get("rolled_out") or [],
    }

    if not meta.get("eligible"):
        context[_LAST_SEEN_KEY] = current_site
        out = {
            "applied": False,
            "reason": "empty_pool",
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
            "reason": "present_list" if present_filtered else "chance_miss",
            "location": label,
            **out_base,
        }
        if departed:
            out["departed"] = departed
        return out

    context[_LAST_SEEN_KEY] = current_site
    out = {
        "applied": False,
        "reason": "may_be_met",
        "location": label,
        "names": _offer_occupants(context, occupants),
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
        reason = "empty_pool" if not meta.get("eligible") else "roster_inject_failed"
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
        f"Arrival already underway: {who} is now present{where}. Open on their arrival "
        "and give them a beat of presence, keeping off-scene cast out."
    )


def clear_pending_encounter(context: Dict[str, Any]) -> None:
    context.pop("pending_encounter", None)
