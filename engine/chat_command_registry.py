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
    math_parts = rest.split(" ", 1)
    if len(math_parts) != 2:
        return None
    try:
        amt = int(math_parts[0])
    except ValueError:
        return None
    target_name = _strip_wrapping_quotes(math_parts[1])
    target = get_active_character(context, target_name)
    if not target:
        events.append(_sys(f"No one named {target_name} is in the scene."))
        return CommandResult(events=events)
    if "Incapacitated" in target["state"].get("conditions", []):
        return None
    stats = target["state"]["stats"]
    h_name = state.config.get("system_math", {}).get("health_stat", "HP")
    if command == "/damage":
        stats["hp"] -= amt
        events.append(_impact(f"{target['name']} took {amt} damage."))
        if stats["hp"] <= 0:
            stats["hp"] = 0
            target["state"].setdefault("conditions", []).append("Incapacitated")
            events.append(_impact(f"{target['name']} is defeated."))
    else:
        stats["hp"] = min(stats["max_hp"], stats["hp"] + amt)
        events.append(_sys(f"{target['name']} healed {amt} {h_name}."))
    return CommandResult(events=events)


def _cmd_stat(command: str, rest: str, context: dict, state) -> CommandResult | None:
    stat_parts = rest.split(None, 2)
    if len(stat_parts) < 3:
        return None
    stat_name = stat_parts[0].lower()
    try:
        amt = int(stat_parts[1])
    except ValueError:
        return None
    target = get_active_character(context, stat_parts[2])
    if not target or stat_name != "ce":
        return None
    stats = target["state"].setdefault("stats", {})
    stats["ce"] = max(0, int(stats.get("ce", 0)) + amt)
    return CommandResult(events=[_sys(f"{target['name']} CE {amt:+d}.")])


def _cmd_spawn(command: str, rest: str, context: dict, state) -> CommandResult | None:
    events: list[dict] = []
    match = re.search(r'"([^"]+)"', rest)
    char_name = match.group(1) if match else rest.strip()
    char = state.get_character(char_name)
    if not char or any(c["name"].lower() == char["name"].lower() for c in context["characters"]):
        return None
    entity_ref = str(
        char.get("character_id") or char.get("char_key") or char.get("name") or char_name
    ).strip()
    spawned = False
    try:
        from engine.memory.policy import is_event_sourced_context

        if is_event_sourced_context(context) and entity_ref:
            from engine.ese_apply import apply_ese_ops
            from engine.memory_store import ensure_memory_event_id

            apply_ese_ops(
                [{"type": "spawn_entity", "entity_id": entity_ref}],
                context,
                session_id=ensure_memory_event_id(context),
                turn_number=int(context.get("turn_count") or 0),
                persist_changes=True,
            )
            spawned = any(
                str((c or {}).get("name") or "").lower() == str(char.get("name") or "").lower()
                for c in context.get("characters") or []
            )
    except Exception:
        spawned = False
    if not spawned:
        fresh = copy.deepcopy(char)
        fresh["_presence_origin"] = "spawn"
        context.setdefault("characters", []).append(fresh)
        spawned = True
        try:
            from engine.memory.policy import is_event_sourced_context

            if is_event_sourced_context(context) and entity_ref:
                from engine.ese_apply import persist_applied_ese_ops
                from engine.memory_store import ensure_memory_event_id

                persist_applied_ese_ops(
                    {
                        "applied_ops": [
                            {
                                "type": "spawn_entity",
                                "entity_id": entity_ref,
                                "spawned_name": char.get("name"),
                                "committed": True,
                            }
                        ]
                    },
                    context,
                    session_id=ensure_memory_event_id(context),
                    turn_number=int(context.get("turn_count") or 0),
                    push_character_vitals=True,
                )
        except Exception:
            pass
    if spawned:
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
    return CommandResult(events=events) if events else None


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
        return CommandResult(events=events) if events else None
    char = context["characters"][idx]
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
    try:
        from engine.memory.policy import is_event_sourced_context

        if is_event_sourced_context(context) and entity_ref:
            from engine.ese_apply import apply_ese_ops
            from engine.memory_store import ensure_memory_event_id

            apply_ese_ops(
                [{"type": "despawn_entity", "entity_id": entity_ref}],
                context,
                session_id=ensure_memory_event_id(context),
                turn_number=int(context.get("turn_count") or 0),
                persist_changes=True,
            )
    except Exception:
        pass
    removed = None
    if get_active_character(context, removed_name) is not None:
        idx_live = next(
            (i for i, c in enumerate(context["characters"]) if c is target_char),
            None,
        )
        if idx_live is None:
            idx_live = next(
                (
                    i
                    for i, c in enumerate(context["characters"])
                    if str(c.get("name") or "").strip().lower() == removed_name.lower()
                ),
                None,
            )
        if idx_live is not None:
            removed = context["characters"].pop(idx_live)
            from engine.presence.carried import remember_departure

            if isinstance(removed, dict):
                remember_departure(context, removed)
    else:
        removed = {"name": removed_name}
    if removed:
        if command == "/dead":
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
        return None
    effect_name, duration, target_name = match.group(1), int(match.group(2)), match.group(3)
    target = get_active_character(context, target_name)
    if not target:
        return None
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
    catalog = getattr(context.get("state_manager"), "items_catalog", None) or {}
    add_item(who, item_payload, catalog=catalog)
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
    if not item_name:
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


def _cmd_pass(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    match = re.match(r"^(?:(\d+)h)?\s*(?:(\d+)m)?$", rest.strip())
    if not match or not rest.strip():
        events.append(_sys("Usage: /pass 8h, /pass 30m, /pass 1h30m"))
        return CommandResult(events=events)
    h_str, m_str = match.groups()
    h = int(h_str) if h_str else 0
    m = int(m_str) if m_str else 0
    total_mins = h * 60 + m
    if total_mins > 0:
        from engine.analyst import commit_time_skip

        commit_time_skip(
            context,
            total_mins,
            label=f"/pass {rest.strip()}",
            source="slash_pass",
        )
        time_str = []
        if h > 0:
            time_str.append(f"{h} hour{'s' if h > 1 else ''}")
        if m > 0:
            time_str.append(f"{m} minute{'s' if m > 1 else ''}")
        events.append(_sys(f"*Time advances by {' and '.join(time_str)}.*"))
    return CommandResult(events=events)


def _cmd_day(command: str, rest: str, context: dict, state) -> CommandResult:
    events: list[dict] = []
    try:
        day_n = max(1, int(rest.strip()))
    except ValueError:
        day_n = None
    if day_n is None:
        events.append(_sys("Usage: /day 3"))
    else:
        context.setdefault("chrono", {})["day"] = day_n
        events.append(_sys(f"In-world day set to {day_n}."))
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