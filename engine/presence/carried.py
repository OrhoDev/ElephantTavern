"""Sheet a character carries out of the scene and back in.

The live roster row is a copy of the authored card. Leaving drops that row.
This record is the save-scoped copy that arrives with them next time.

The pocket and unlocked techniques come back as they were. HP, energy,
cooldowns, status effects, and conditions heal across turns spent away and are
fully recovered after five turns. A resource bar settles at its authored start.
A God-mode write replaces the stored numbers and starts that clock over.
Somebody ``/dead`` took out stays out until the player spawns them again.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional

CARRIED_SHEETS_KEY = "carried_sheets"
RECOVERY_TURNS = 5


def remember_departure(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    """Store the body that just left. Recovery counts from this turn."""
    if not isinstance(context, dict) or not isinstance(character, dict):
        return
    record = _capture(character)
    record["away"] = True
    record["left_turn"] = _turn(context)
    record["source"] = "departure"
    _put(context, character, record)


def note_left_behind(context: Dict[str, Any], character: Dict[str, Any], *, companion: bool) -> None:
    """The player moved on without them, and they wait where they were left."""
    record = _get(context, character)
    if isinstance(record, dict) and record.get("away"):
        record["left_behind"] = True
        record["companion"] = companion


def note_sent_away(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    """The player took them out of the scene with ``/remove``."""
    record = _get(context, character)
    if isinstance(record, dict) and record.get("away"):
        record["sent_away"] = True
        record["companion"] = character.get("_presence_origin") == "session"


def note_dead(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    """``/dead`` took them out. Unlike ``/remove``, moving on does not end it."""
    record = _get(context, character)
    if isinstance(record, dict) and record.get("away"):
        record["dead"] = True


def forget_dead(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    record = _get(context, character)
    if isinstance(record, dict):
        record.pop("dead", None)


def is_dead_away(context: Dict[str, Any], character: Any) -> bool:
    return _away_and(context, character, "dead")


def forget_sent_away(context: Dict[str, Any]) -> None:
    """The player moved on. ``/remove`` was about the scene they left."""
    for record in (context.get(CARRIED_SHEETS_KEY) or {}).values():
        if isinstance(record, dict):
            record.pop("sent_away", None)


def _away_and(context: Dict[str, Any], character: Any, mark: str) -> bool:
    record = _get(context, character) if isinstance(character, dict) else None
    return isinstance(record, dict) and bool(record.get("away") and record.get(mark))


def was_left_behind(context: Dict[str, Any], character: Any) -> bool:
    return _away_and(context, character, "left_behind")


def was_sent_away(context: Dict[str, Any], character: Any) -> bool:
    return _away_and(context, character, "sent_away")


def was_companion(context: Dict[str, Any], character: Any) -> bool:
    return _away_and(context, character, "companion")


def apply_carried_sheet(context: Dict[str, Any], character: Dict[str, Any]) -> bool:
    """Overlay a stored sheet onto a character who just entered the roster.

    No record means this is a first arrival: the authored card stands.
    """
    if not isinstance(context, dict) or not isinstance(character, dict):
        return False
    record = _get(context, character)
    if not isinstance(record, dict) or not record.get("away"):
        return False
    turns = _turns_away(context, record)
    state = _state(character)
    if "pocket" in record:
        state["inventory"] = copy.deepcopy(record.get("pocket") or [])
    unlocked = record.get("unlocked")
    if isinstance(unlocked, list):
        state["unlocked_techniques"] = copy.deepcopy(unlocked)
    stored_stats = record.get("stats")
    if isinstance(stored_stats, dict):
        state["stats"] = _recovered_stats(stored_stats, turns, _bar_starts(context))
        if record.get("dead"):
            state["stats"]["hp"] = state["stats"].get("max_hp") or 1
    state["cooldowns"] = _recovered_counts(record.get("cooldowns") or {}, turns)
    state["status_effects"] = _recovered_status(record.get("status_effects") or {}, turns)
    if record.get("status_adjusted"):
        state["status_adjusted"] = copy.deepcopy(record["status_adjusted"])
    if turns >= RECOVERY_TURNS:
        state["conditions"] = []
    else:
        state["conditions"] = copy.deepcopy(record.get("conditions") or [])
    _after_stats(context, character)
    # The restored body is present now. A second add must not heal it again.
    present = _capture(character)
    present["away"] = False
    present["left_turn"] = None
    present["source"] = "present"
    _put(context, character, present)
    return True


def note_present_sheet(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    """God-mode (or any direct) edit of someone still in the scene.

    The live row stays the body on the roster. This replaces the stored sheet
    so a later leave starts from the overwrite rather than an older departure.
    """
    if not isinstance(context, dict) or not isinstance(character, dict):
        return
    record = _capture(character)
    record["away"] = False
    record["left_turn"] = None
    record["source"] = "god"
    _put(context, character, record)


def overwrite_absent_stats(
    context: Dict[str, Any],
    name: str,
    updates: Dict[str, Any],
) -> bool:
    """Replace stored pool numbers for someone who is not in the scene.

    The new numbers are the departure values, and the five-turn clock starts
    over. The pocket is left as it was. Returns False when the name is not a
    known character and has no stored sheet.
    """
    if not isinstance(context, dict):
        return False
    cleaned: Dict[str, int] = {}
    for key, value in (updates or {}).items():
        token = str(key or "").strip()
        if not token or isinstance(value, bool):
            continue
        try:
            cleaned[token] = int(value)
        except (TypeError, ValueError):
            continue
    if not cleaned:
        return False
    stub = {"name": str(name or "").strip()}
    record = _get(context, stub)
    if not isinstance(record, dict):
        record = _record_from_card(context, stub["name"])
        if not isinstance(record, dict):
            return False
    stats = record.get("stats")
    if not isinstance(stats, dict):
        stats = {}
        record["stats"] = stats
    stats.update(cleaned)
    record["away"] = True
    record["left_turn"] = _turn(context)
    record["source"] = "god"
    holder = _card_char(context, stub["name"]) or stub
    _put(context, holder, record)
    return True


def overwrite_absent_cooldown(
    context: Dict[str, Any],
    name: str,
    technique: str,
    *,
    turns: Optional[int] = None,
    clear: bool = False,
) -> bool:
    """Set or clear one stored cooldown for someone off the roster.

    Other cooldowns stay. The five-turn clock restarts from the stored pools.
    """
    if not isinstance(context, dict):
        return False
    tech = str(technique or "").strip()
    if not tech:
        return False
    stub = {"name": str(name or "").strip()}
    record = _get(context, stub)
    if not isinstance(record, dict):
        record = _record_from_card(context, stub["name"])
        if not isinstance(record, dict):
            return False
    cds = record.get("cooldowns")
    if not isinstance(cds, dict):
        cds = {}
    else:
        cds = dict(cds)
    if clear or turns is None or int(turns) <= 0:
        cds.pop(tech, None)
    else:
        cds[tech] = int(turns)
    record["cooldowns"] = cds
    record["away"] = True
    record["left_turn"] = _turn(context)
    record["source"] = "god"
    holder = _card_char(context, stub["name"]) or stub
    _put(context, holder, record)
    return True


def park_absent_for_edit(context: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    """Put an off-scene body on the roster long enough for a God-mode pocket edit.

    The row is the stored sheet when they have already left, otherwise the card.
    """
    if not isinstance(context, dict):
        return None
    stub = {"name": str(name or "").strip()}
    if not stub["name"]:
        return None
    card = _card_char(context, stub["name"])
    record = _get(context, stub if card is None else card)
    if isinstance(card, dict):
        row = copy.deepcopy(card)
    elif isinstance(record, dict):
        row = {"name": stub["name"], "state": {}}
    else:
        return None
    if isinstance(record, dict):
        _install_exact(row, record)
    row["_carried_parked"] = True
    context.setdefault("characters", []).append(row)
    return row


def absent_pockets(context: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """What each person who left is still carrying, by lower-case name. Read only."""
    here = {
        str(c.get("name") or "").strip().lower()
        for c in context.get("characters") or [] if isinstance(c, dict)
    }
    out: Dict[str, Dict[str, Any]] = {}
    for record in (context.get(CARRIED_SHEETS_KEY) or {}).values():
        if not isinstance(record, dict) or not record.get("away"):
            continue
        name = str(record.get("name") or "").strip()
        if name and name.lower() not in here:
            out[name.lower()] = {"name": name, "state": {"inventory": record.get("pocket") or []}}
    return out


def edit_absent_pocket(context: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    """A detached copy of the body an off-scene character will walk back in with.

    The live roster is not changed. An existing departure keeps its recovery
    clock. The caller edits ``state.inventory`` and then ``commit_absent_pocket``.
    """
    if not isinstance(context, dict):
        return None
    stub_name = str(name or "").strip()
    if not stub_name:
        return None
    card = _card_char(context, stub_name)
    holder = card if isinstance(card, dict) else {"name": stub_name}
    record = _get(context, holder)
    if isinstance(card, dict):
        row = copy.deepcopy(card)
    elif isinstance(record, dict):
        row = {"name": stub_name, "state": {}}
    else:
        return None
    if isinstance(record, dict):
        _install_exact(row, record)
        row["_absent_had_sheet"] = bool(record.get("away"))
        row["_absent_left_turn"] = record.get("left_turn")
        row["_absent_source"] = record.get("source")
    else:
        row["_absent_had_sheet"] = False
    row["_absent_edit"] = True
    return row


def commit_absent_pocket(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    """Store the edited pocket. The recovery clock stays on an existing departure."""
    if not isinstance(context, dict) or not isinstance(character, dict):
        return
    if not character.get("_absent_edit"):
        return
    record = _capture(character)
    record["away"] = True
    if character.get("_absent_had_sheet"):
        record["left_turn"] = character.get("_absent_left_turn")
        record["source"] = character.get("_absent_source") or "departure"
    else:
        record["left_turn"] = None
        record["source"] = "absent-pocket"
    holder = _card_char(context, str(record.get("name") or "")) or character
    _put(context, holder, record)


def unpark_absent(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    """Drop a parked row and store it as the new departure, clock restarted."""
    if not isinstance(context, dict) or not isinstance(character, dict):
        return
    roster = context.get("characters")
    if isinstance(roster, list):
        context["characters"] = [row for row in roster if row is not character]
    character.pop("_carried_parked", None)
    remember_departure(context, character)


def has_away_sheet(context: Dict[str, Any], character: Dict[str, Any]) -> bool:
    record = _get(context, character)
    return isinstance(record, dict) and bool(record.get("away"))


def _capture(character: Dict[str, Any]) -> Dict[str, Any]:
    state = character.get("state") if isinstance(character.get("state"), dict) else {}
    inventory = state.get("inventory")
    if not isinstance(inventory, list):
        from engine.inventory import default_inventory_list

        inventory = default_inventory_list(character)
    unlocked = state.get("unlocked_techniques")
    stats = state.get("stats")
    cooldowns = state.get("cooldowns")
    status = state.get("status_effects")
    conditions = state.get("conditions")
    return {
        "name": str(character.get("name") or "").strip(),
        "pocket": copy.deepcopy(inventory) if isinstance(inventory, list) else [],
        "unlocked": copy.deepcopy(unlocked) if isinstance(unlocked, list) else [],
        "stats": copy.deepcopy(stats) if isinstance(stats, dict) else {},
        "cooldowns": copy.deepcopy(cooldowns) if isinstance(cooldowns, dict) else {},
        "status_effects": copy.deepcopy(status) if isinstance(status, dict) else {},
        "status_adjusted": copy.deepcopy(state.get("status_adjusted") or {}),
        "conditions": copy.deepcopy(conditions) if isinstance(conditions, list) else [],
    }


def _install_exact(character: Dict[str, Any], record: Dict[str, Any]) -> None:
    state = _state(character)
    if "pocket" in record:
        state["inventory"] = copy.deepcopy(record.get("pocket") or [])
    unlocked = record.get("unlocked")
    if isinstance(unlocked, list):
        state["unlocked_techniques"] = copy.deepcopy(unlocked)
    if isinstance(record.get("stats"), dict):
        state["stats"] = copy.deepcopy(record["stats"])
    if isinstance(record.get("cooldowns"), dict):
        state["cooldowns"] = copy.deepcopy(record["cooldowns"])
    if isinstance(record.get("status_effects"), dict):
        state["status_effects"] = copy.deepcopy(record["status_effects"])
    if record.get("status_adjusted"):
        state["status_adjusted"] = copy.deepcopy(record["status_adjusted"])
    if isinstance(record.get("conditions"), list):
        state["conditions"] = copy.deepcopy(record["conditions"])


def _bar_starts(context: Dict[str, Any]) -> Dict[str, Any]:
    from engine.resource_bars import bars_from_context

    return {bar["stat_key"]: bar["start"] for bar in bars_from_context(context)}


def _recovered_stats(stats: Dict[str, Any], turns: int, bar_starts: Dict[str, Any]) -> Dict[str, Any]:
    healed = copy.deepcopy(stats)
    if turns <= 0:
        return healed
    frac = 1.0 if turns >= RECOVERY_TURNS else turns / RECOVERY_TURNS
    for key, value in list(healed.items()):
        token = str(key)
        if token.startswith("max_") or token.startswith("min_"):
            continue
        rest = _as_number(bar_starts.get(token, healed.get(f"max_{token}")))
        current = _as_number(value)
        if rest is None or current is None:
            continue
        blended = current + (rest - current) * frac
        if isinstance(value, int) and not isinstance(value, bool):
            healed[key] = int(round(blended))
        else:
            healed[key] = blended
    return healed


def _recovered_counts(raw: Any, turns: int) -> Dict[str, int]:
    if turns >= RECOVERY_TURNS or not isinstance(raw, dict):
        return {}
    out: Dict[str, int] = {}
    for key, value in raw.items():
        token = str(key or "").strip()
        if not token:
            continue
        try:
            left = int(value) - int(turns)
        except (TypeError, ValueError):
            continue
        if left > 0:
            out[token] = left
    return out


def _recovered_status(raw: Any, turns: int) -> Dict[str, int]:
    """Positive durations tick down. ``-1`` holds until the fifth turn, then clears."""
    if turns >= RECOVERY_TURNS or not isinstance(raw, dict):
        return {}
    out: Dict[str, int] = {}
    for key, value in raw.items():
        token = str(key or "").strip()
        if not token:
            continue
        try:
            duration = int(value)
        except (TypeError, ValueError):
            continue
        if duration < 0:
            out[token] = duration
            continue
        left = duration - int(turns)
        if left > 0:
            out[token] = left
    return out


def _as_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _turns_away(context: Dict[str, Any], record: Dict[str, Any]) -> int:
    left = record.get("left_turn")
    try:
        start = int(left)
    except (TypeError, ValueError):
        return 0
    return max(0, _turn(context) - start)


def _turn(context: Dict[str, Any]) -> int:
    try:
        return int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        return 0


def _state(character: Dict[str, Any]) -> Dict[str, Any]:
    state = character.get("state")
    if not isinstance(state, dict):
        state = {}
        character["state"] = state
    return state


def _after_stats(context: Dict[str, Any], character: Dict[str, Any]) -> None:
    try:
        from engine.combat_state import sync_incapacitation_from_hp

        sync_incapacitation_from_hp(character)
    except Exception:
        pass
    try:
        from engine.resource_bars import bars_from_context, refresh_resource_captions

        refresh_resource_captions(character, bars_from_context(context))
    except Exception:
        pass


def _aliases(character: Dict[str, Any], context: Dict[str, Any]) -> list:
    keys: list = []

    def add(raw: Any) -> None:
        text = str(raw or "").strip().lower()
        if text and text not in keys:
            keys.append(text)

    ref = str(
        character.get("character_id") or character.get("char_key") or character.get("name") or ""
    ).strip()
    if ref:
        try:
            from engine.presence.roster import resolve_world_entity_key

            add(resolve_world_entity_key(ref, context))
        except Exception:
            pass
    add(character.get("character_id"))
    add(character.get("char_key"))
    add(character.get("name"))
    if ref:
        add(ref)
    return keys


def _bucket(context: Dict[str, Any]) -> Dict[str, Any]:
    raw = context.get(CARRIED_SHEETS_KEY)
    if not isinstance(raw, dict):
        raw = {}
        context[CARRIED_SHEETS_KEY] = raw
    return raw


def _get(context: Dict[str, Any], character: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    raw = context.get(CARRIED_SHEETS_KEY)
    if not isinstance(raw, dict):
        return None
    for alias in _aliases(character, context):
        row = raw.get(alias)
        if isinstance(row, dict):
            return row
    return None


def _put(context: Dict[str, Any], character: Dict[str, Any], record: Dict[str, Any]) -> None:
    aliases = _aliases(character, context)
    if not aliases:
        return
    before = _get(context, character)
    if record.get("away") and isinstance(before, dict) and before.get("dead"):
        record["dead"] = True
    bucket = _bucket(context)
    primary = aliases[0]
    for alias in aliases[1:]:
        bucket.pop(alias, None)
    bucket[primary] = record


def _card_char(context: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    sm = context.get("state_manager")
    if sm is None:
        return None
    try:
        from engine.presence.roster import resolve_world_entity_key

        key = resolve_world_entity_key(name, context)
    except Exception:
        key = None
    found = None
    getter = getattr(sm, "get_character", None)
    if key and callable(getter):
        found = getter(key)
    if not isinstance(found, dict) and callable(getter):
        found = getter(name)
    return found if isinstance(found, dict) else None


def _record_from_card(context: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    card = _card_char(context, name)
    if not isinstance(card, dict):
        return None
    return _capture(card)
