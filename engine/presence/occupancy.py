"""Occupancy encounters — authored cast who belong at the current site."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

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
    found: List[Tuple[str, str, Dict[str, Any]]] = []
    for key, record in roster.items():
        if not _is_available(record):
            continue
        display = str(record.get("name") or key).strip()
        if not display:
            continue
        if display.lower() in excluded:
            continue
        if is_entity_in_active_scene(key, context):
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
        row = dict(record) if isinstance(record, dict) else {}
        row["_occupancy_live_here"] = live_here
        found.append((str(key), display, row))

    return found


def _occupancy_priority(record: Dict[str, Any]) -> int:
    pri = encounter_priority_from_record(record)
    if record.get("_occupancy_live_here"):
        pri += 100
    return pri


def _occupancy_arrival_chance(record: Dict[str, Any]) -> float:
    """Per-card chance: locals default on; off-site barge-in is opt-in.

    Authored home/work do not gate *eligibility*, but unmarked cards only
    auto-arrive when ``_occupancy_live_here``. Set ``encounter_chance`` to mint
    a wanderer who can show up elsewhere.
    """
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
        ok, shown = remove_entity_from_active_scene(key or name, context)
        if not ok:
            continue
        departed.append(str(shown or name))
        if restore_label:
            _restore_leaver_location(context, str(shown or name), restore_label)
    return departed


_CO_TRAVEL_RE = re.compile(
    r"(?ix)\b(?:with|and)\s+([A-Za-z][\w\s'.\-]{0,40}?)(?:\s*,|\s+and\s+|\s+to\b|\s+head\b|\s+go\b|\W*$)"
)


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
        fragment = str(m.group(1) or "").strip().lower()
        for name in roster:
            if name in fragment or fragment in name:
                found.add(name)
    for name in roster:
        esc = re.escape(name)
        if re.search(rf"(?ix)\b{esc}\s+and\s+i\b", blob):
            found.add(name)
        if re.search(rf"(?ix)\bi\s+and\s+{esc}\b", blob):
            found.add(name)
        if re.search(rf"(?ix)\bbring(?:s|ing)?\s+{esc}\b", blob):
            found.add(name)
        if re.search(rf"(?ix)\bwith\s+{esc}\b", blob):
            found.add(name)
        first = name.split()[0] if name else ""
        if first and first != name:
            esc_first = re.escape(first)
            if re.search(rf"(?ix)\b{esc_first}\s+and\s+i\b", blob):
                found.add(name)
            if re.search(rf"(?ix)\bi\s+and\s+{esc_first}\b", blob):
                found.add(name)
            if re.search(rf"(?ix)\bbring(?:s|ing)?\s+{esc_first}\b", blob):
                found.add(name)
            if re.search(rf"(?ix)\bwith\s+{esc_first}\b", blob):
                found.add(name)
    return found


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
        first = name.split()[0] if name else ""
        if first and first.lower() != name.lower():
            tokens.append(first)
        for token in tokens:
            esc = re.escape(token)
            if re.search(rf"(?ix)\b(?:leave|leaving|left)(?:\s+behind)?\s+{esc}\b", blob):
                found.add(name.lower())
            elif re.search(rf"(?ix)\bwithout\s+{esc}\b", blob):
                found.add(name.lower())
            elif re.search(rf"(?ix)\b{esc}\s+stays?\b", blob):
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
        loc["current"] = label
    else:
        row["location"] = {"current": label}
    if promote_session:
        row["_presence_origin"] = "session"
    if shown:
        _restore_leaver_location(context, shown, label)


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
    keep = set(_travel_companion_names(user_input, context))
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
        ok, shown = remove_entity_from_active_scene(key or name, context)
        if not ok:
            continue
        shown_name = str(shown or name)
        removed.append(shown_name)
        _restore_leaver_location(context, shown_name, restore)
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
    for key, display in occupants:
        ok, name = add_entity_to_active_scene(key, context, origin="occupancy")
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


def try_schedule_encounter(
    context: Dict[str, Any],
    *,
    exclude_names: Optional[set] = None,
    allow_names: Optional[set] = None,
) -> Dict[str, Any]:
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
