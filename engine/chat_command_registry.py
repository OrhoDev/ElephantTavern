"""Slash-command handlers and COMMAND_REGISTRY for play/chat commands."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Callable

from engine.context import get_active_character
from engine.inventory import (
    add_item,
    ensure_state_inventory,
    format_inventory_for_prompt,
    item_qty,
    lookup_catalog_entry,
    remove_item,
    resolve_item_input,
)

from engine.chat_commands import (
    _HELP_LINES,
    _WEEKDAY_ALIASES,
    _finish_god_op,
    _format_clock_from_minutes,
    _parse_quoted_target_payload,
    _parse_time_to_minutes,
    _pop_slash_token,
    _record_style_feedback,
    _resolve_roster_target,
    _roster_name,
    _session_prefs,
    _strip_wrapping_quotes,
)


@dataclass
class CommandResult:
    events: list[dict] = field(default_factory=list)
    error: str | None = None
    halt: bool = False


CommandHandler = Callable[[str, str, dict, object], CommandResult | None]


def _sys(text: str) -> dict:
    return {"type": "system", "text": text}


def _impact(text: str) -> dict:
    return {"type": "impact", "text": text}


def _usage(events: list[dict], text: str) -> None:
    events.append(_sys(text))


def apply_command_result(turn_events, result: CommandResult | None) -> bool:
    """Append registry events to turn_events. Returns True if caller should return early."""
    if result is None:
        return False
    if turn_events is not None and result.events:
        turn_events.extend(result.events)
    return bool(result.halt)


def _cmd_help(command: str, rest: str, context: dict, state) -> CommandResult:
    return CommandResult(events=[_sys("Commands:\n" + "\n".join(_HELP_LINES))])


def _cmd_damage_heal(command: str, rest: str, context: dict, state) -> CommandResult | None:
    events: list[dict] = []
    stripped = str(rest or "").strip()
    math_parts = stripped.split(" ", 1)
    if len(math_parts) != 2:
        return CommandResult(events=[_sys(f"{command} needs an amount and a name.")])
    try:
        amt = int(math_parts[0])
    except ValueError:
        return CommandResult(events=[_sys(f"{command} needs an amount and a name.")])
    target_name = _strip_wrapping_quotes(math_parts[1])
    target = get_active_character(context, target_name)
    if not target:
        events.append(_sys(f"No one named {target_name} is in the scene."))
        return CommandResult(events=events)
    # These two commands are the HP write, including on someone already
    # Incapacitated. A general "cannot act" check must not swallow them.
    stats = target["state"]["stats"]
    h_name = state.config.get("system_math", {}).get("health_stat", "HP")
    if command == "/damage":
        stats["hp"] -= amt
        events.append(_impact(f"{target['name']} took {amt} damage."))
        if stats["hp"] <= 0:
            events.append(_impact(f"{target['name']} is defeated."))
    else:
        stats["hp"] = min(stats["max_hp"], stats["hp"] + amt)
        events.append(_sys(f"{target['name']} healed {amt} {h_name}."))
    from engine.combat_state import sync_incapacitation_from_hp

    sync_incapacitation_from_hp(target)
    return CommandResult(events=events)


def _cmd_stat(command: str, rest: str, context: dict, state) -> CommandResult | None:
    usage = CommandResult(events=[_sys("Usage: /stat energy +5 CharacterName")])
    stat_parts = rest.split(None, 2)
    if len(stat_parts) < 3 or stat_parts[0].lower() not in {"ce", "energy", "stamina"}:
        return usage
    try:
        amt = int(stat_parts[1])
    except ValueError:
        return usage
    target_name = _strip_wrapping_quotes(stat_parts[2])
    target = get_active_character(context, target_name)
    if not target:
        return CommandResult(events=[_sys(f"No one named {target_name} is in the scene.")])
    stats = target["state"].setdefault("stats", {})
    if "energy" in stats:
        key = "energy"
    elif "ce" in stats:
        key = "ce"
    else:
        return CommandResult(events=[_sys(f"{target['name']} has no energy pool.")])
    stats[key] = max(0, int(stats.get(key, 0)) + amt)
    ceiling_key = "max_energy" if key == "energy" else "max_ce"
    ceiling = stats.get(ceiling_key)
    if ceiling is None and key == "ce":
        ceiling = stats.get("max_energy")
    if ceiling is not None:
        try:
            stats[key] = min(int(ceiling), int(stats[key]))
        except (TypeError, ValueError):
            pass
    label = "Energy"
    sm = context.get("state_manager") if isinstance(context, dict) else None
    cfg = getattr(sm, "config", None) if sm is not None else None
    if isinstance(cfg, dict):
        math = cfg.get("system_math") or {}
        label = str(math.get("energy_stat") or label)
    return CommandResult(events=[_sys(f"{target['name']} {label} {amt:+d}.")])


def _cmd_spawn(command: str, rest: str, context: dict, state) -> CommandResult | None:
    events: list[dict] = []
    match = re.search(r'"([^"]+)"', rest)
    char_name = match.group(1) if match else rest.strip()
    if not char_name:
        return CommandResult(events=[_sys('Usage: /spawn "Character Name"')])
    char = state.get_character(char_name)
    if not char:
        return CommandResult(events=[_sys(f"No character named {char_name} in this world.")])
    if any(c["name"].lower() == char["name"].lower() for c in context["characters"]):
        return CommandResult(events=[_sys(f"{char['name']} is already in the scene.")])
    entity_ref = str(
        char.get("character_id") or char.get("char_key") or char.get("name") or char_name
    ).strip()
    label = str(char.get("name") or char_name)
    from engine.presence.carried import forget_dead, was_companion

    # Undoing a companion the last move left behind: they travel along again.
    origin = "session" if was_companion(context, char) else "spawn"
    durable = False
    try:
        from engine.memory.policy import is_event_sourced_context

        durable = bool(is_event_sourced_context(context) and entity_ref)
    except Exception as ex:
        events.append(_sys(f"Could not spawn {label}: {ex}"))
        return CommandResult(events=events)
    if durable:
        # The roster changes only after apply_ese_ops commits. A raise used to
        # fall through and append a live copy with no ESE row.
        roster_before = copy.deepcopy(context.get("characters") or [])
        preserved_ids = {
            "memory_event_id": context.get("memory_event_id"),
            "memory_session_id": context.get("memory_session_id"),
        }
        try:
            from engine.ese_apply import apply_ese_ops
            from engine.memory_store import ensure_memory_event_id

            apply_ese_ops(
                [{
                    "type": "spawn_entity",
                    "entity_id": entity_ref,
                    "committed": True,
                    "presence_origin": origin,
                    "raise_dead": True,
                }],
                context,
                session_id=ensure_memory_event_id(context),
                turn_number=int(context.get("turn_count") or 0),
                persist_changes=True,
            )
        except Exception as ex:
            context["characters"] = roster_before
            for key, value in preserved_ids.items():
                if value is None:
                    context.pop(key, None)
                else:
                    context[key] = value
            events.append(_sys(f"Could not spawn {label}: {ex}"))
            return CommandResult(events=events)
        present = any(
            str((row or {}).get("name") or "").lower() == label.lower()
            for row in context.get("characters") or []
            if isinstance(row, dict)
        )
        if not present:
            events.append(_sys(f"Could not spawn {label}."))
            return CommandResult(events=events)
    else:
        fresh = copy.deepcopy(char)
        fresh["_presence_origin"] = origin
        forget_dead(context, char)
        context.setdefault("characters", []).append(fresh)
    context["_canon_override_applied"] = True
    allowed = context.setdefault("_turn_allowed_spawns", [])
    for token in (
        char.get("character_id"),
        char.get("char_key"),
        char.get("name"),
        char_name,
    ):
        low = str(token or "").strip().lower()
        if low and low not in allowed:
            allowed.append(low)
    events.append(_sys(f"Summoned {char['name']}."))
    return CommandResult(events=events)


def _cmd_encounter(command: str, rest: str, context: dict, state) -> CommandResult:
    from engine.presence import force_encounter

    events: list[dict] = []
    outcome = force_encounter(context, rest.strip().strip('"'))
    if outcome.get("applied"):
        who = ", ".join(outcome.get("names") or [])
        events.append(_sys(f"Encounter: {who} is here."))
    elif outcome.get("reason") in ("no_authored_occupants", "empty_pool"):
        events.append(
            _sys(
                f"No authored character is placed at {outcome.get('location')}. "
                "Nobody is invented."
            )
        )
    elif outcome.get("reason") == "chance_miss":
        eligible = ", ".join(outcome.get("eligible") or []) or "none"
        rolled = ", ".join(outcome.get("rolled_out") or []) or "none"
        events.append(
            _sys(
                f"Encounter chance miss at {outcome.get('location')}. "
                f"Eligible: {eligible}. Rolled out: {rolled}."
            )
        )
    else:
        events.append(_sys(f"Encounter skipped ({outcome.get('reason')})."))
    return CommandResult(events=events)


def _ese_despawn_committed(result, entity_ref: str, removed_name: str) -> bool:
    """True when the apply batch kept a committed despawn of this character."""
    if not isinstance(result, dict):
        return False
    ref = str(entity_ref or "").strip().lower()
    name = str(removed_name or "").strip().lower()
    if not ref and not name:
        return False
    for op in result.get("applied_ops") or []:
        if not isinstance(op, dict):
            continue
        if str(op.get("type") or "").strip() != "despawn_entity":
            continue
        if op.get("committed") is False:
            continue
        op_ref = str(op.get("entity_id") or "").strip().lower()
        op_name = str(op.get("despawned_name") or "").strip().lower()
        if (ref and op_ref == ref) or (name and op_name == name) or (ref and op_name == ref):
            return True
    return False


def _drop_live_character(context: dict, target_char, removed_name: str) -> dict | None:
    """Pop one roster row and remember the departure. A missing row is already gone."""
    if get_active_character(context, removed_name) is None:
        return {"name": removed_name}
    characters = context.get("characters") or []
    idx_live = next((i for i, c in enumerate(characters) if c is target_char), None)
    if idx_live is None:
        idx_live = next(
            (
                i
                for i, c in enumerate(characters)
                if str(c.get("name") or "").strip().lower() == removed_name.lower()
            ),
            None,
        )
    if idx_live is None:
        return None
    removed = characters.pop(idx_live)
    from engine.presence.carried import remember_departure

    if isinstance(removed, dict):
        remember_departure(context, removed)
        return removed
    return {"name": removed_name}


def _restore_remove_ids(context: dict, preserved_ids: dict) -> None:
    for key, value in preserved_ids.items():
        if value is None:
            context.pop(key, None)
        else:
            context[key] = value


def _cmd_remove_dead(command: str, rest: str, context: dict, state) -> CommandResult | None:
    events: list[dict] = []
    target_char = _resolve_roster_target(context, rest)
    idx = None
    if target_char:
        idx = next((i for i, c in enumerate(context["characters"]) if c is target_char), None)
    if idx is None:
        if rest.strip():
            events.append(
                _sys(
                    f"No one in scene matches {rest.strip()!r}. "
                    "Try the exact name or a shorter substring."
                )
            )
        else:
            events.append(_sys(f'Usage: {command} "Character Name"'))
        return CommandResult(events=events)
    char = context["characters"][idx]
    before_dead = copy.deepcopy(context.get("characters") or []) if command == "/dead" else None
    if command == "/dead":
        char["state"].setdefault("stats", {}).setdefault("hp", 0)
        char["state"]["stats"]["hp"] = 0
        char["state"].setdefault("conditions", [])
        if "Incapacitated" not in char["state"]["conditions"]:
            char["state"]["conditions"].append("Incapacitated")
    entity_ref = str(
        char.get("character_id") or char.get("char_key") or char.get("name") or rest
    ).strip()
    removed_name = str(char.get("name") or entity_ref)
    durable = False
    try:
        from engine.memory.policy import is_event_sourced_context

        durable = bool(is_event_sourced_context(context) and entity_ref)
    except Exception as ex:
        events.append(_sys(f"Could not remove {removed_name}: {ex}"))
        return CommandResult(events=events)
    if durable:
        # The roster loses this character only after apply_ese_ops commits.
        # A raise used to fall through and pop the live row with no ESE row.
        roster_before = copy.deepcopy(context.get("characters") or [])
        preserved_ids = {
            "memory_event_id": context.get("memory_event_id"),
            "memory_session_id": context.get("memory_session_id"),
        }
        try:
            from engine.ese_apply import apply_ese_ops
            from engine.memory_store import ensure_memory_event_id

            result = apply_ese_ops(
                [{
                    "type": "despawn_entity",
                    "entity_id": entity_ref,
                    "committed": True,
                }],
                context,
                session_id=ensure_memory_event_id(context),
                turn_number=int(context.get("turn_count") or 0),
                persist_changes=True,
            )
        except Exception as ex:
            context["characters"] = before_dead if before_dead is not None else roster_before
            _restore_remove_ids(context, preserved_ids)
            events.append(_sys(f"Could not remove {removed_name}: {ex}"))
            return CommandResult(events=events)
        if not _ese_despawn_committed(result, entity_ref, removed_name):
            context["characters"] = before_dead if before_dead is not None else roster_before
            events.append(_sys(f"Could not remove {removed_name}."))
            return CommandResult(events=events)
    removed = _drop_live_character(context, target_char, removed_name)
    if removed:
        from engine.presence.carried import note_dead, note_sent_away

        note_sent_away(context, char)
        if command == "/dead":
            note_dead(context, char)
            events.append(_sys(f"{removed['name']} defeated and removed from scene."))
        else:
            events.append(_sys(f"Removed {removed['name']} from scene."))
    elif rest.strip():
        events.append(
            _sys(f"Could not remove {rest.strip()!r} (not in scene or protected).")
        )
    return CommandResult(events=events) if events else None


def _cmd_condition(command: str, rest: str, context: dict, state) -> CommandResult | None:
    match = re.search(r'"([^"]+)"\s+(\d+)\s+(.+)', rest)
    if not match:
        return CommandResult(events=[_sys('Usage: /condition "Stunned" 2 CharacterName')])
    effect_name, duration = match.group(1), int(match.group(2))
    target_name = _strip_wrapping_quotes(match.group(3))
    target = get_active_character(context, target_name)
    if not target:
        return CommandResult(events=[_sys(f"No one named {target_name} is in the scene.")])
    from engine.status_mechanics import apply_status_to_character

    stored, turns = apply_status_to_character(target, effect_name, duration=duration)
    turn_label = "until cleared" if turns < 0 else f"{turns}T"
    return CommandResult(
        events=[_sys(f"{target['name']} afflicted with {stored} ({turn_label})")]
    )


def _cmd_style_feedback(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    _record_style_feedback(command, rest, context, state, events)
    return CommandResult(events=events)


def _cmd_give(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    target_name, item_payload = _parse_quoted_target_payload(rest)
    if not target_name or not item_payload:
        events.append(
            _sys('Usage: /give "Character Name" "Item name"  (or /give OneWordName Item name)')
        )
        return CommandResult(events=events)
    who = get_active_character(context, target_name)
    if not who:
        events.append(_sys(f"No character in scene matching '{target_name}'."))
        return CommandResult(events=events)
    from engine.session_items import effective_items_catalog, known_item_id

    catalog = effective_items_catalog(context)
    known = known_item_id(context, item_payload, holder=who)
    added = add_item(
        who, {"id": known, "name": item_payload} if known else item_payload, catalog=catalog
    )
    catalog_id = str((added or {}).get("id") or "").strip()
    if catalog_id:
        from engine.story_objects import sync_pocket_card

        try:
            qty = int((added or {}).get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        try:
            turn_no = int(context.get("turn_count") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        sync_pocket_card(
            context,
            holder=who,
            catalog_id=catalog_id,
            label=str((added or {}).get("name") or item_payload).strip(),
            held=qty > 0,
            turn_number=turn_no,
        )
    inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=300)
    events.append(
        _sys(f"GAVE to {who['name']}: {item_payload.strip()}. Inventory: {inv}")
    )
    return CommandResult(events=events)


def _cmd_take(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    target_name, spec = _parse_quoted_target_payload(rest)
    if not target_name or not spec:
        events.append(
            _sys(
                'Usage: /take "Character Name" item_id_or_name  '
                "(match is case-insensitive)"
            )
        )
        return CommandResult(events=events)
    who = get_active_character(context, target_name)
    if not who:
        events.append(_sys(f"No character in scene matching '{target_name}'."))
        return CommandResult(events=events)
    n, snap = remove_item(who, spec)
    if n <= 0:
        events.append(
            _sys(
                f"No stack matched '{spec}' on {who['name']} "
                "(use /inv to see ids and names)."
            )
        )
    else:
        label = (snap or {}).get("name") or spec
        catalog_id = str((snap or {}).get("id") or "").strip()
        if catalog_id:
            from engine.story_objects import sync_pocket_card

            try:
                turn_no = int(context.get("turn_count") or 0)
            except (TypeError, ValueError):
                turn_no = 0
            sync_pocket_card(
                context,
                holder=who,
                catalog_id=catalog_id,
                label=str(label).strip(),
                held=item_qty(who, catalog_id) > 0,
                turn_number=turn_no,
            )
        inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=300)
        events.append(_sys(f"TOOK ×{n} {label} from {who['name']}. Inventory: {inv}"))
    return CommandResult(events=events)


def _cmd_inv(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    q = rest.strip().strip('"')
    if not q:
        lines = []
        for c in context["characters"]:
            ensure_state_inventory(c)
            inv = format_inventory_for_prompt(c["state"]["inventory"], max_chars=400)
            lines.append(f"{c['name']}: {inv}")
        msg = "\n".join(lines) if lines else "No characters in scene."
        events.append(_sys(msg))
    else:
        who = get_active_character(context, q)
        if not who:
            events.append(_sys(f"No character in scene matching '{q}'."))
        else:
            ensure_state_inventory(who)
            inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=500)
            events.append(_sys(f"{who['name']}: {inv}"))
    return CommandResult(events=events)


def _cmd_ginv(command: str, rest: str, context: dict, state) -> CommandResult:
    inv = context.setdefault("global_inventory", [])
    if not inv:
        msg = "Global inventory is empty."
    else:
        parts = []
        for it in inv:
            if isinstance(it, dict):
                name = str(it.get("name") or it.get("id") or "?")
                qty = int(it.get("qty", 1) or 1)
                parts.append(f"{name} ×{qty}" if qty != 1 else name)
            else:
                parts.append(str(it))
        msg = "Global inventory: " + ", ".join(parts[:30])
    return CommandResult(events=[_sys(msg)])


def _cmd_gadd(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    item_name = rest.strip().strip('"')
    if not item_name or '"' in item_name:
        events.append(_sys('Usage: /gadd "Item name"'))
        return CommandResult(events=events)
    inv = context.setdefault("global_inventory", [])
    matched = None
    for it in inv:
        if isinstance(it, dict) and str(it.get("name", "")).lower() == item_name.lower():
            matched = it
            break
    catalog = getattr(context.get("state_manager"), "items_catalog", None) or {}
    if matched:
        matched["qty"] = int(matched.get("qty", 1) or 1) + 1
    else:
        lib = lookup_catalog_entry(catalog, item_name)
        if lib:
            inv.append(resolve_item_input({"id": lib.get("id"), "qty": 1}, catalog))
        else:
            inv.append({"id": item_name.lower().replace(" ", "_")[:64], "name": item_name, "qty": 1})
    events.append(_sys(f"Added to global inventory: {item_name}"))
    return CommandResult(events=events)


def _cmd_guse(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    item_name = rest.strip().strip('"')
    if not item_name:
        events.append(_sys('Usage: /guse "Item name"'))
        return CommandResult(events=events)
    inv = context.setdefault("global_inventory", [])
    idx = -1
    for i, it in enumerate(inv):
        if isinstance(it, dict) and str(it.get("name", "")).lower() == item_name.lower():
            idx = i
            break
    if idx < 0:
        events.append(_sys(f"Global inventory has no '{item_name}'."))
    else:
        it = inv[idx]
        qty = int(it.get("qty", 1) or 1) - 1
        if qty <= 0:
            inv.pop(idx)
        else:
            it["qty"] = qty
        events.append(_sys(f"Used global item: {item_name}"))
    return CommandResult(events=events)


def _cmd_time(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    mins = _parse_time_to_minutes(rest)
    if mins is None:
        events.append(_sys("Usage: /time 14:30  or  /time 870  (minutes from midnight)"))
        return CommandResult(events=events)
    from engine.analyst import commit_clock_set

    commit_clock_set(
        context,
        mins,
        label=f"/time {rest.strip()}",
        source="slash_time",
    )
    events.append(_sys(f"World time set to {_format_clock_from_minutes(mins)}."))
    return CommandResult(events=events)


def _cmd_roll(command: str, rest: str, context: dict, state) -> CommandResult:
    return CommandResult(events=[_sys("Usage: /roll I climb the wall, or /roll hard I climb the wall")])


def _cmd_pass(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    match = re.match(r"^(?:(\d+)w)?\s*(?:(\d+)d)?\s*(?:(\d+)h)?\s*(?:(\d+)m)?$", rest.strip().lower())
    if not match or not rest.strip():
        events.append(_sys("Usage: /pass 8h, /pass 30m, /pass 1h30m, /pass 3d, /pass 2w"))
        return CommandResult(events=events)
    w, d, h, m = (int(part or 0) for part in match.groups())
    total_mins = ((w * 7 + d) * 24 + h) * 60 + m
    if total_mins > 0:
        from engine.analyst import commit_time_skip

        commit_time_skip(
            context,
            total_mins,
            label=f"/pass {rest.strip()}",
            source="slash_pass",
        )
        time_str = []
        if w > 0:
            time_str.append(f"{w} week{'s' if w > 1 else ''}")
        if d > 0:
            time_str.append(f"{d} day{'s' if d > 1 else ''}")
        if h > 0:
            time_str.append(f"{h} hour{'s' if h > 1 else ''}")
        if m > 0:
            time_str.append(f"{m} minute{'s' if m > 1 else ''}")
        events.append(_sys(f"*Time advances by {' and '.join(time_str)}.*"))
    return CommandResult(events=events)


def _cmd_storyline(command: str, rest: str, context: dict, state) -> CommandResult:
    from engine.storylines.commands import run

    return CommandResult(events=[_sys(run(context, rest))])


def _cmd_day(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    try:
        day_n = int(rest.strip())
    except ValueError:
        day_n = None
    if day_n is None:
        events.append(_sys("Usage: /day 3"))
    else:
        from engine.analyst import commit_day_set

        marked = commit_day_set(
            context,
            day_n,
            label=f"/day {rest.strip()}",
            source="slash_day",
        )
        shown = int((marked or {}).get("day") or max(1, day_n))
        events.append(_sys(f"In-world day set to {shown}."))
    return CommandResult(events=events)


def _cmd_location(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    label = rest.strip().strip('"')
    if not label:
        events.append(_sys("Usage: /location Market square"))
        return CommandResult(events=events)
    from engine.presence.boundary import commit_scene_with_side_effects

    info = commit_scene_with_side_effects(context, label, source="slash_location")
    from engine.dm_sandbox import is_character_dm_session

    if is_character_dm_session(context):
        try:
            from engine.dm_sandbox import maybe_mint_sandbox_location

            maybe_mint_sandbox_location(context, (info or {}).get("label") or label)
        except Exception:
            pass
    shown = (info or {}).get("label") or label
    events.append(_sys(f"Scene location set to {shown}."))
    return CommandResult(events=events)


def _cmd_weekday(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    key = rest.strip().lower()
    target = _WEEKDAY_ALIASES.get(key)
    if target is None:
        events.append(_sys("Usage: /weekday mon  (sun–sat)"))
    else:
        ch = context.setdefault("chrono", {})
        day = max(1, int(ch.get("day", 1)))
        ch["start_weekday"] = (target - (day - 1)) % 7
        events.append(_sys(f"Weekday anchor set to {key.title()}."))
    return CommandResult(events=events)


def _cmd_weather(command: str, rest: str, context: dict, state) -> CommandResult:
    label = rest.strip().strip('"')
    sp = _session_prefs(context)
    sp["weather"] = label
    text = f"Weather set to {label or '-'}." if label else "Weather cleared."
    return CommandResult(events=[_sys(text)])


def _cmd_chapter(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    try:
        n = max(1, min(500, int(rest.strip())))
    except ValueError:
        n = None
    if n is None:
        events.append(_sys("Usage: /chapter 20  (turns per chapter)"))
    else:
        sp = _session_prefs(context)
        sp["chapter_turns"] = n
        events.append(_sys(f"Chapter length set to {n} turns."))
    return CommandResult(events=events)


def _cmd_lock(command: str, rest: str, context: dict, state) -> CommandResult:
    from engine.session_locks import (
        is_location_locked,
        is_time_locked,
        pins_frozen,
        set_location_locked,
        set_time_locked,
    )

    events: list[dict] = []
    if pins_frozen(context):
        return CommandResult(
            events=[_sys("Wait for world-state update to finish.")],
            halt=True,
        )
    key = rest.strip().lower()
    if not key:
        tl = "on" if is_time_locked(context) else "off"
        ll = "on" if is_location_locked(context) else "off"
        events.append(
            _sys(f"Time pin: {tl}. Location pin: {ll}. Use /lock time or /lock location.")
        )
    elif key in ("time", "clock"):
        set_time_locked(context, True)
        events.append(_sys("Time pinned (slash and Look still set the clock)."))
    elif key in ("location", "scene", "loc"):
        set_location_locked(context, True)
        events.append(_sys("Location pinned (slash and Look still set the scene)."))
    else:
        events.append(_sys("Usage: /lock time  or  /lock location"))
    return CommandResult(events=events)


def _cmd_unlock(command: str, rest: str, context: dict, state) -> CommandResult:
    from engine.session_locks import pins_frozen, set_location_locked, set_time_locked

    events: list[dict] = []
    if pins_frozen(context):
        return CommandResult(
            events=[_sys("Wait for world-state update to finish.")],
            halt=True,
        )
    key = rest.strip().lower()
    if key in ("time", "clock"):
        set_time_locked(context, False)
        events.append(_sys("Time pin released."))
    elif key in ("location", "scene", "loc"):
        set_location_locked(context, False)
        events.append(_sys("Location pin released."))
    else:
        events.append(_sys("Usage: /unlock time  or  /unlock location"))
    return CommandResult(events=events)


def _cmd_mood(command: str, rest: str, context: dict, state) -> CommandResult:
    return CommandResult(
        events=[_sys("Mood is not stored. Tone stays in the scene.")]
    )


def _cmd_rel(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    subject, tail = _pop_slash_token(rest)
    obj, tail = _pop_slash_token(tail)
    predicate, memo = _pop_slash_token(tail)
    memo = _strip_wrapping_quotes(memo)
    if not subject or not obj or not predicate:
        _usage(
            events,
            'Usage: /rel "Subject" "Object" trusts  (optional memo after the predicate)',
        )
        return CommandResult(events=events)
    subj = _roster_name(context, subject) or subject
    target = _roster_name(context, obj) or obj
    op = {
        "op": "relation",
        "subject": subj,
        "object": target,
        "predicate": predicate,
    }
    if memo:
        op["memo"] = memo
    op["visibility"] = "public"
    if _finish_god_op(context, op, events):
        bit = f"{subj} {predicate} {target}."
        if memo:
            bit = f"{subj} {predicate} {target} ({memo})."
        _usage(events, bit)
    return CommandResult(events=events)


def _cmd_place(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    name, label = _pop_slash_token(rest)
    label = _strip_wrapping_quotes(label)
    if not name or not label:
        _usage(events, 'Usage: /place "Character" back room')
        return CommandResult(events=events)
    who = _roster_name(context, name) or name
    if _finish_god_op(
        context,
        {"op": "location", "entity": who, "label": label},
        events,
    ):
        _usage(events, f"{who} place set to {label}.")
    return CommandResult(events=events)


def _cmd_combat(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    flag = rest.strip().lower()
    if flag not in ("on", "off"):
        _usage(events, "Usage: /combat on  or  /combat off")
    elif _finish_god_op(context, {"op": "combat", "active": flag == "on"}, events):
        _usage(events, f"Combat {flag}.")
    return CommandResult(events=events)


def _alias(handler: CommandHandler, *commands: str) -> dict[str, CommandHandler]:
    return {cmd: handler for cmd in commands}


COMMAND_REGISTRY: dict[str, CommandHandler] = {}
COMMAND_REGISTRY.update(_alias(_cmd_help, "/help", "/commands", "/?"))
COMMAND_REGISTRY.update(_alias(_cmd_damage_heal, "/damage", "/heal"))
COMMAND_REGISTRY["/stat"] = _cmd_stat
COMMAND_REGISTRY["/spawn"] = _cmd_spawn
COMMAND_REGISTRY["/encounter"] = _cmd_encounter
COMMAND_REGISTRY.update(_alias(_cmd_remove_dead, "/remove", "/dead"))
COMMAND_REGISTRY["/condition"] = _cmd_condition
COMMAND_REGISTRY.update(_alias(_cmd_style_feedback, "/good", "/bad"))
COMMAND_REGISTRY["/give"] = _cmd_give
COMMAND_REGISTRY["/take"] = _cmd_take
COMMAND_REGISTRY["/inv"] = _cmd_inv
COMMAND_REGISTRY["/ginv"] = _cmd_ginv
COMMAND_REGISTRY["/gadd"] = _cmd_gadd
COMMAND_REGISTRY["/guse"] = _cmd_guse
COMMAND_REGISTRY.update(_alias(_cmd_time, "/time", "/clock"))
COMMAND_REGISTRY["/pass"] = _cmd_pass
COMMAND_REGISTRY["/roll"] = _cmd_roll
COMMAND_REGISTRY.update(_alias(_cmd_storyline, "/storyline", "/storylines"))
COMMAND_REGISTRY["/day"] = _cmd_day
COMMAND_REGISTRY.update(_alias(_cmd_location, "/location", "/scene", "/loc"))
COMMAND_REGISTRY["/weekday"] = _cmd_weekday
COMMAND_REGISTRY["/weather"] = _cmd_weather
COMMAND_REGISTRY["/chapter"] = _cmd_chapter
COMMAND_REGISTRY["/lock"] = _cmd_lock
COMMAND_REGISTRY["/unlock"] = _cmd_unlock
COMMAND_REGISTRY["/mood"] = _cmd_mood
COMMAND_REGISTRY["/rel"] = _cmd_rel
COMMAND_REGISTRY["/place"] = _cmd_place
COMMAND_REGISTRY["/combat"] = _cmd_combat


def dispatch_registry_command(
    command: str,
    rest: str,
    context: dict,
    state,
    turn_events,
) -> bool:
    """Run a registered handler. Returns True when handle_command should return."""
    handler = COMMAND_REGISTRY.get(command)
    if handler is None:
        return False
    result = handler(command, rest, context, state)
    return apply_command_result(turn_events, result)