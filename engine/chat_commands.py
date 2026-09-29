import json
import re

from engine.context import get_active_character, record_narration_feedback
from engine.universe_manager import mark_character_dead
from engine.inventory import (
    add_item,
    lookup_catalog_entry,
    remove_item,
    ensure_state_inventory,
    format_inventory_for_prompt,
    resolve_item_input,
)

_USE_HEAD_RE = re.compile(r"^\s*/use(?:\s+|:)(.*)$", re.IGNORECASE | re.DOTALL)
_NARRATION_SLASH_PREFIXES = frozenset({"/ooc", "/use"})


def is_narration_slash_prefix(raw: str) -> bool:
    """True for slashes that start a play turn instead of a command-mode exit."""
    first = str(raw or "").strip().split(None, 1)
    if not first:
        return False
    return first[0].lower() in _NARRATION_SLASH_PREFIXES


def _technique_labels(state) -> list:
    catalog = getattr(state, "techniques_catalog", None) or {}
    labels = []
    for tid in list(getattr(state, "techniques", {}) or {}):
        labels.append((tid, str(tid)))
        entry = catalog.get(tid) if isinstance(catalog, dict) else None
        if isinstance(entry, dict):
            disp = str(entry.get("name") or "").strip()
            if disp and disp.lower() != str(tid).lower():
                labels.append((tid, disp))
    return labels


def _label_mentioned(label: str, haystack: str) -> bool:
    text = str(label or "").strip().lower()
    if len(text) < 3:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(text)}(?![a-z0-9])", haystack))


def _match_quoted_or_mentioned(user_input: str, labels: list):
    quoted_match = re.search(r'"([^"]+)"', user_input or "")
    if quoted_match:
        extracted = quoted_match.group(1).strip().lower()
        for tid, label in labels:
            if label.lower() == extracted:
                return tid
    clean_input = re.sub(r"[*.,!?]", "", str(user_input or "").lower()).strip()
    labels_sorted = sorted(labels, key=lambda pair: len(pair[1]), reverse=True)
    for tid, label in labels_sorted:
        if _label_mentioned(label, clean_input):
            return tid
    return None


def _match_technique_from_front(rest: str, labels: list):
    """Match a catalog label at the start of `/use` remainder. Returns (tid, leftover)."""
    rest_stripped = str(rest or "").strip()
    if not rest_stripped:
        return None, ""
    quoted = re.match(r'^"([^"]+)"\s*(.*)$', rest_stripped)
    if quoted:
        extracted = quoted.group(1).strip()
        leftover = quoted.group(2).strip()
        for tid, label in labels:
            if label.lower() == extracted.lower():
                return tid, leftover
        return extracted, leftover
    lower = rest_stripped.lower()
    for tid, label in sorted(labels, key=lambda pair: len(str(pair[1])), reverse=True):
        lab = str(label or "").strip()
        if len(lab) < 2:
            continue
        lab_l = lab.lower()
        if lower == lab_l:
            return tid, ""
        if lower.startswith(lab_l) and (len(lower) == len(lab_l) or not lower[len(lab_l)].isalnum()):
            leftover = rest_stripped[len(lab):].lstrip(" ,.-")
            return tid, leftover
    return rest_stripped, ""


def apply_use_prefix(user_input, context):
    """Rewrite `/use Name [action]` into narration text. Returns (line, tech_id) or (None, None)."""
    match = _USE_HEAD_RE.match(str(user_input or ""))
    if not match:
        return None, None
    rest = match.group(1).strip()
    if not rest:
        return None, None
    state = context["state_manager"]
    labels = _technique_labels(state)
    tid, leftover = _match_technique_from_front(rest, labels)
    display = str(tid or rest).strip()
    catalog = getattr(state, "techniques_catalog", None) or {}
    if tid and isinstance(catalog, dict):
        entry = catalog.get(tid)
        if isinstance(entry, dict) and entry.get("name"):
            display = str(entry.get("name")).strip() or display
    line = f"I use {display}"
    if leftover:
        line = f"{line} {leftover}"
    if not line.endswith("."):
        line += "."
    return line, tid


def is_combat_move(user_input, context):
    rewritten, use_tid = apply_use_prefix(user_input, context)
    haystack = rewritten if rewritten is not None else user_input
    state = context["state_manager"]
    labels = _technique_labels(state)
    if use_tid:
        return True, use_tid
    matched = _match_quoted_or_mentioned(haystack, labels)
    if matched:
        return True, matched
    return False, None


_SELF_TECHNIQUE_RE = re.compile(
    r"\bi\s+(?:use|cast|fire|activate|channel|unleash)\b",
    re.IGNORECASE,
)
_ORDER_VERB_RE = re.compile(
    r"\b(?:tell|ask|order|have|command|get)\b",
    re.IGNORECASE,
)
_ORDER_ACTION_RE = re.compile(
    r"\b(?:use|cast|fire|activate|channel|unleash)\b",
    re.IGNORECASE,
)


def resolve_directed_technique_order(user_input, context):
    """Detect NPC-directed technique orders (not player self-use).

    Returns ``(npc_name, tech_id)`` when the player is telling/asking an in-scene
    non-player to use a catalog technique. Returns ``None`` for ``/use``, clear
    first-person self-use, or when no in-scene NPC order is found.
    """
    raw = str(user_input or "").strip()
    if not raw:
        return None

    rewritten, use_tid = apply_use_prefix(raw, context)
    if rewritten is not None or use_tid:
        # Explicit /use is always player self-use.
        return None

    is_combat, tech_id = is_combat_move(raw, context)
    if not is_combat or not tech_id:
        return None

    if _SELF_TECHNIQUE_RE.search(raw):
        return None

    if not _ORDER_VERB_RE.search(raw) or not _ORDER_ACTION_RE.search(raw):
        return None

    from engine.context.runtime import get_active_character, is_session_player

    roster = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    npcs = [c for c in roster if not is_session_player(c, context)]
    # Prefer longer display names so "Guild Officer Kesh" wins over "Kesh".
    candidates = []
    for npc in npcs:
        name = str(npc.get("name") or "").strip()
        tokens: list[str] = []
        if name:
            tokens.append(name)
            # Also accept first / last name alone ("tell Mira to use …").
            for part in re.split(r"\s+", name):
                if len(part) >= 3:
                    tokens.append(part)
        for key in ("character_id", "char_key"):
            tok = str(npc.get(key) or "").strip().replace("_", " ")
            if tok and tok.lower() not in {t.lower() for t in tokens}:
                tokens.append(tok)
        candidates.extend(tokens)
    # Dedupe preserving longest-first order.
    seen = set()
    uniq = []
    for label in sorted(candidates, key=len, reverse=True):
        key = label.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(label)
    candidates = uniq

    hay = raw
    for label in candidates:
        # tell Mira to use … / order Mira Ashford to fire …
        pat = re.compile(
            rf"\b(?:tell|ask|order|have|command|get)\s+"
            rf"(?:{re.escape(label)})\s+to\s+"
            rf"(?:use|cast|fire|activate|channel|unleash)\b",
            re.IGNORECASE,
        )
        if not pat.search(hay):
            continue
        resolved = get_active_character(context, label)
        if resolved is None or is_session_player(resolved, context):
            continue
        npc_name = str(resolved.get("name") or label).strip()
        return npc_name, tech_id
    return None


def _build_referee_world_context(state, scene, user_input, budget_chars: int | None = None) -> str:
    """
    World-rules context for the referee LLM. Uses the NCE canon index so the
    referee sees the same activated lore the narrator does (just with a much
    smaller char budget). Falls back to a flat dump of `state.world_rules`
    when NCE is unavailable.
    """
    if budget_chars is None:
        from engine.model_context import referee_lore_char_budget

        budget_chars = referee_lore_char_budget()
    try:
        budget_chars = max(120, int(budget_chars))
    except (TypeError, ValueError):
        budget_chars = 800
    nce_engine = getattr(state, "nce", None)
    if nce_engine is not None:
        try:
            picked = nce_engine.build_referee_world_context(
                scene=scene or "",
                user_input=user_input or "",
                budget_chars=budget_chars,
            )
            if picked:
                return json.dumps(picked, sort_keys=True)
        except Exception:
            # Fall through to baseline on any compile/runtime issue.
            pass

    # Baseline fallback - first two world-rule sections, each clamped so the
    # whole JSON stays under the budget.
    if not getattr(state, "world_rules", None):
        return "{}"
    per_section = max(120, budget_chars // 2)
    selected = {}
    for k in list(state.world_rules.keys())[:2]:
        v = state.world_rules[k]
        if not isinstance(v, str) or not v.strip():
            continue
        snippet = v.strip()
        if len(snippet) > per_section:
            snippet = snippet[: per_section - 1].rstrip() + "…"
        selected[k] = snippet
    return json.dumps(selected, sort_keys=True)


def _parse_quoted_target_payload(rest: str):
    """
    Parse ``rest`` into (target_name, payload).

    Supported forms:
    - ``"Full Name" item text`` or ``"Full Name" "quoted item"``
    - ``OneWordTarget item text`` (first token = target, rest = payload)
    """
    rest = (rest or "").strip()
    if not rest:
        return None, None
    if not rest.startswith('"'):
        parts = rest.split(None, 1)
        if len(parts) == 2:
            return parts[0], parts[1].strip().strip('"')
        return None, None
    end = rest.find('"', 1)
    if end < 1:
        return None, None
    target = rest[1:end]
    tail = rest[end + 1 :].strip()
    if not tail:
        return target, None
    if tail.startswith('"'):
        end2 = tail.find('"', 1)
        if end2 > 0:
            return target, tail[1:end2]
        return target, tail[1:].strip()
    return target, tail


_WEEKDAY_ALIASES = {
    "sun": 0, "sunday": 0,
    "mon": 1, "monday": 1,
    "tue": 2, "tues": 2, "tuesday": 2,
    "wed": 3, "wednesday": 3,
    "thu": 4, "thur": 4, "thurs": 4, "thursday": 4,
    "fri": 5, "friday": 5,
    "sat": 6, "saturday": 6,
}


def _format_clock_from_minutes(minutes: int) -> str:
    m = int(minutes) % (24 * 60)
    hh = m // 60
    mm = m % 60
    return f"{hh:02d}:{mm:02d}"


def _parse_time_to_minutes(raw: str):
    """Parse HH:MM, HH:MM am/pm, or minutes-from-midnight. Returns int or None."""
    s = (raw or "").strip().lower()
    if not s:
        return None
    if s.isdigit():
        return max(0, min(24 * 60 - 1, int(s)))
    m = re.match(r"^(\d{1,2}):(\d{2})(?:\s*(am|pm))?$", s)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2))
    mer = m.group(3)
    if mer == "pm" and hh < 12:
        hh += 12
    if mer == "am" and hh == 12:
        hh = 0
    if not mer and hh <= 12 and "am" not in s and "pm" not in s:
        pass
    return max(0, min(24 * 60 - 1, hh * 60 + mm))


def _session_prefs(context) -> dict:
    sp = context.setdefault("session_prefs", {
        "chapter_turns": 20,
        "chapter_names": {},
        "weather": "",
        "temp": "",
        "narration_verbosity": "normal",
        "prose_format": "asterisk",
    })
    if not isinstance(sp, dict):
        sp = {"chapter_turns": 20, "chapter_names": {}, "weather": "", "temp": "", "narration_verbosity": "normal", "prose_format": "asterisk"}
        context["session_prefs"] = sp
    return sp


def normalize_sys_command(raw: str) -> str:
    """Map strict key=value SYS_COMMAND payloads to slash commands (legacy slash passthrough)."""
    raw = (raw or "").strip(' .,"\'')
    if not raw or raw.startswith("/"):
        return raw

    pairs = {}
    for part in raw.split(","):
        part = part.strip()
        if "=" not in part:
            continue
        key, val = part.split("=", 1)
        pairs[key.strip().lower()] = val.strip()

    target = pairs.get("target", "")
    stat = pairs.get("stat", "").upper()
    delta = pairs.get("delta", "")
    condition = (pairs.get("condition") or "None").strip()

    if not target:
        return raw

    if condition.lower() not in ("none", ""):
        return f'/condition "{condition}" 1 {target}'

    if stat not in ("HP", "CE") or not delta:
        return raw

    try:
        delta_val = int(str(delta).lstrip("+"))
    except ValueError:
        return raw

    if stat == "HP":
        if delta_val < 0:
            return f"/damage {abs(delta_val)} {target}"
        if delta_val > 0:
            return f"/heal {delta_val} {target}"
        return raw

    sign = "" if delta_val < 0 else "+"
    return f"/stat ce {sign}{delta_val} {target}"


# Kept in sync with frontend/src/constants/slashCommands.js — only list what
# handle_command (or the OOC pre-pass) actually implements.
_HELP_LINES = [
    "/help - this list",
    "/spawn \"CharacterName\" - bring a character into the scene",
    "/encounter [hint] - force the occupancy check for this location (debug)",
    "/damage amount character - subtract HP",
    "/heal amount character - restore HP",
    "/stat ce +5 character - adjust a secondary stat",
    "/condition \"effect\" duration character - apply a status effect",
    "/remove character - remove from scene",
    "/dead character - drop to 0 HP and remove from scene",
    "/use TechniqueName [action] - declare a named technique this turn",
    "/ooc your instruction - narrator directive for this turn only",
    "/good optional note - save this narration as liked style",
    "/bad optional note - save this narration as disliked style",
    "/give \"Character Name\" \"Item name\" - add an item",
    "/take \"Character Name\" item_id_or_name - remove an item",
    "/inv [CharacterName] - list inventory",
    "/ginv - list global inventory",
    "/gadd \"Item name\" - add a global item",
    "/guse \"Item name\" - consume a global item",
    "/time 14:30 - set the world clock",
    "/day 3 - set the in-world day",
    "/weekday fri - set the weekday anchor",
    "/location Market square - set the scene location (alias /scene, /loc)",
    "/weather light rain - set weather (empty clears)",
    "/chapter 20 - turns per chapter",
    "/lock time|location - pin clock or scene against auto updates",
    "/unlock time|location - release a pin",
]


def handle_command(cmd_input, context, turn_events=None):
    """Processes commands and optionally appends UI events"""
    state = context["state_manager"]
    parts = cmd_input.split(" ", 1)
    command = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""

    if command in ("/help", "/commands", "/?"):
        if turn_events is not None:
            turn_events.append({
                "type": "system",
                "text": "Commands:\n" + "\n".join(_HELP_LINES),
            })
    elif command in ["/damage", "/heal"]:
        math_parts = rest.split(" ", 1)
        if len(math_parts) == 2:
            try:
                amt = int(math_parts[0])
                target = get_active_character(context, math_parts[1])
                if target:
                    if "Incapacitated" in target["state"].get("conditions",[]): return
                    
                    stats = target["state"]["stats"]
                    h_name = state.config.get("system_math", {}).get("health_stat", "HP")
                    
                    if command == "/damage":
                        stats["hp"] -= amt
                        if turn_events is not None: turn_events.append({"type": "impact", "text": f"{target['name']} took {amt} damage."})
                        if stats["hp"] <= 0:
                            stats["hp"] = 0
                            target["state"].setdefault("conditions",[]).append("Incapacitated")
                            if turn_events is not None: turn_events.append({"type": "impact", "text": f"{target['name']} is defeated."})
                    else:
                        stats["hp"] = min(stats["max_hp"], stats["hp"] + amt)
                        if turn_events is not None: turn_events.append({"type": "system", "text": f"{target['name']} healed {amt} {h_name}."})
            except ValueError:
                pass
    elif command == "/stat":
        stat_parts = rest.split(None, 2)
        if len(stat_parts) >= 3:
            stat_name = stat_parts[0].lower()
            try:
                amt = int(stat_parts[1])
            except ValueError:
                return
            target = get_active_character(context, stat_parts[2])
            if target and stat_name == "ce":
                stats = target["state"].setdefault("stats", {})
                stats["ce"] = max(0, int(stats.get("ce", 0)) + amt)
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"{target['name']} CE {amt:+d}."})
    elif command == "/spawn":
        match = re.search(r'"([^"]+)"', rest)
        char_name = match.group(1) if match else rest.strip()
        char = state.get_character(char_name)
        if char and not any(c["name"].lower() == char["name"].lower() for c in context["characters"]):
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
                import copy

                context.setdefault("characters", []).append(copy.deepcopy(char))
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
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"Summoned {char['name']}."})
    elif command == "/encounter":
        from engine.presence import force_encounter

        outcome = force_encounter(context, rest.strip().strip('"'))
        if turn_events is not None:
            if outcome.get("applied"):
                who = ", ".join(outcome.get("names") or [])
                turn_events.append({
                    "type": "system",
                    "text": f"Encounter: {who} is here.",
                })
            elif outcome.get("reason") == "no_authored_occupants":
                turn_events.append({
                    "type": "system",
                    "text": (
                        f"No authored character is placed at {outcome.get('location')}. "
                        "Nobody is invented."
                    ),
                })
            elif outcome.get("reason") == "chance_miss":
                eligible = ", ".join(outcome.get("eligible") or []) or "none"
                rolled = ", ".join(outcome.get("rolled_out") or []) or "none"
                turn_events.append({
                    "type": "system",
                    "text": (
                        f"Encounter chance miss at {outcome.get('location')}. "
                        f"Eligible: {eligible}. Rolled out: {rolled}."
                    ),
                })
            else:
                turn_events.append({
                    "type": "system",
                    "text": f"Encounter skipped ({outcome.get('reason')}).",
                })
    elif command in ["/remove", "/dead"]:
        raw = rest.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1].strip()
        target_char = get_active_character(context, raw)
        idx = None
        if target_char:
            idx = next((i for i, c in enumerate(context["characters"]) if c is target_char), None)
        if idx is not None:
            char = context["characters"][idx]
            if command == "/dead":
                char["state"].setdefault("stats", {}).setdefault("hp", 0)
                char["state"]["stats"]["hp"] = 0
                char["state"].setdefault("conditions", [])
                if "Incapacitated" not in char["state"]["conditions"]:
                    char["state"]["conditions"].append("Incapacitated")
            entity_ref = str(
                char.get("character_id") or char.get("char_key") or char.get("name") or raw
            ).strip()
            removed = None
            try:
                from engine.memory.policy import is_event_sourced_context
                if is_event_sourced_context(context) and entity_ref:
                    from engine.ese_apply import apply_ese_ops
                    from engine.memory_store import ensure_memory_event_id

                    removed_name = str(char.get("name") or entity_ref)
                    apply_ese_ops(
                        [{"type": "despawn_entity", "entity_id": entity_ref}],
                        context,
                        session_id=ensure_memory_event_id(context),
                        turn_number=int(context.get("turn_count") or 0),
                        persist_changes=True,
                    )
                    removed = {"name": removed_name}
            except Exception:
                removed = None
            if removed is None:
                removed = context["characters"].pop(idx)
            if turn_events is not None:
                if command == "/dead":
                    turn_events.append({"type": "system", "text": f"{removed['name']} defeated and removed from scene."})
                else:
                    turn_events.append({"type": "system", "text": f"Removed {removed['name']} from scene."})
            if command == "/dead":
                try:
                    world_name = state.world_name if hasattr(state, "world_name") else "jjk"
                    mark_character_dead(world_name, removed["name"], session_id=context.get("session_id"))
                except Exception:
                    pass
        elif turn_events is not None and raw:
            turn_events.append({
                "type": "system",
                "text": f"No one in scene matches {raw!r}. Try the exact name or a shorter substring.",
            })
    elif command == "/condition":
        match = re.search(r'"([^"]+)"\s+(\d+)\s+(.+)', rest)
        if match:
            effect_name, duration, target_name = match.group(1), int(match.group(2)), match.group(3)
            target = get_active_character(context, target_name)
            if target:
                from engine.status_mechanics import apply_status_to_character
                stored, turns = apply_status_to_character(
                    target, effect_name, duration=duration,
                )
                turn_label = "until cleared" if turns < 0 else f"{turns}T"
                if turn_events is not None:
                    turn_events.append({
                        "type": "system",
                        "text": f"{target['name']} afflicted with {stored} ({turn_label})",
                    })
    elif command == "/good":
        snap = context.get("_feedback_snapshot") or {}
        ui = snap.get("user_input") or ""
        nar = (snap.get("narration_text") or "").strip()
        world = getattr(state, "world_name", None) or "jjk"
        if not nar:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "No narration to save - play a normal turn first, then /good.",
                })
        else:
            record_narration_feedback(world, "good", ui, nar, rest)
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Saved liked style for this world (injected into prompts; not fine-tuning).",
                })
    elif command == "/bad":
        snap = context.get("_feedback_snapshot") or {}
        ui = snap.get("user_input") or ""
        nar = (snap.get("narration_text") or "").strip()
        world = getattr(state, "world_name", None) or "jjk"
        if not nar:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "No narration to flag - play a normal turn first, then /bad.",
                })
        else:
            record_narration_feedback(world, "bad", ui, nar, rest)
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Saved disliked pattern for this world (steers away in prompts; not fine-tuning).",
                })
    elif command == "/give":
        target_name, item_payload = _parse_quoted_target_payload(rest)
        if not target_name or not item_payload:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": 'Usage: /give "Character Name" "Item name"  (or /give OneWordName Item name)',
                })
        else:
            who = get_active_character(context, target_name)
            if not who:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"No character in scene matching '{target_name}'."})
            else:
                catalog = getattr(context.get("state_manager"), "items_catalog", None) or {}
                add_item(who, item_payload, catalog=catalog)
                if turn_events is not None:
                    inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=300)
                    turn_events.append({
                        "type": "system",
                        "text": f"GAVE to {who['name']}: {item_payload.strip()}. Inventory: {inv}",
                    })
    elif command == "/take":
        target_name, spec = _parse_quoted_target_payload(rest)
        if not target_name or not spec:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": 'Usage: /take "Character Name" item_id_or_name  (match is case-insensitive)',
                })
        else:
            who = get_active_character(context, target_name)
            if not who:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"No character in scene matching '{target_name}'."})
            else:
                n, snap = remove_item(who, spec)
                if n <= 0:
                    if turn_events is not None:
                        turn_events.append({
                            "type": "system",
                            "text": f"No stack matched '{spec}' on {who['name']} (use /inv to see ids and names).",
                        })
                else:
                    if turn_events is not None:
                        label = (snap or {}).get("name") or spec
                        inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=300)
                        turn_events.append({
                            "type": "system",
                            "text": f"TOOK ×{n} {label} from {who['name']}. Inventory: {inv}",
                        })
    elif command == "/inv":
        q = rest.strip().strip('"')
        if not q:
            lines = []
            for c in context["characters"]:
                ensure_state_inventory(c)
                inv = format_inventory_for_prompt(c["state"]["inventory"], max_chars=400)
                lines.append(f"{c['name']}: {inv}")
            msg = "\n".join(lines) if lines else "No characters in scene."
            if turn_events is not None:
                turn_events.append({"type": "system", "text": msg})
        else:
            who = get_active_character(context, q)
            if not who:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"No character in scene matching '{q}'."})
            else:
                ensure_state_inventory(who)
                inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=500)
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"{who['name']}: {inv}"})
    elif command == "/ginv":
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
        if turn_events is not None:
            turn_events.append({"type": "system", "text": msg})
    elif command == "/gadd":
        item_name = rest.strip().strip('"')
        if not item_name:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": 'Usage: /gadd "Item name"'})
        else:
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
            if turn_events is not None:
                turn_events.append({"type": "system", "text": f"Added to global inventory: {item_name}"})
    elif command == "/guse":
        item_name = rest.strip().strip('"')
        if not item_name:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": 'Usage: /guse "Item name"'})
        else:
            inv = context.setdefault("global_inventory", [])
            idx = -1
            for i, it in enumerate(inv):
                if isinstance(it, dict) and str(it.get("name", "")).lower() == item_name.lower():
                    idx = i
                    break
            if idx < 0:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"Global inventory has no '{item_name}'."})
            else:
                it = inv[idx]
                qty = int(it.get("qty", 1) or 1) - 1
                if qty <= 0:
                    inv.pop(idx)
                else:
                    it["qty"] = qty
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"Used global item: {item_name}"})
    elif command in ("/time", "/clock"):
        mins = _parse_time_to_minutes(rest)
        if mins is None:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Usage: /time 14:30  or  /time 870  (minutes from midnight)",
                })
        else:
            from engine.analyst import commit_clock_set

            commit_clock_set(
                context,
                mins,
                label=f"/time {rest.strip()}",
                source="slash_time",
            )
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": f"World time set to {_format_clock_from_minutes(mins)}.",
                })
    elif command == "/pass":
        match = re.match(r'^(?:(\d+)h)?\s*(?:(\d+)m)?$', rest.strip())
        if not match or not rest.strip():
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Usage: /pass 8h, /pass 30m, /pass 1h30m"})
        else:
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
                if turn_events is not None:
                    time_str = []
                    if h > 0:
                        time_str.append(f"{h} hour{'s' if h > 1 else ''}")
                    if m > 0:
                        time_str.append(f"{m} minute{'s' if m > 1 else ''}")
                    turn_events.append({"type": "system", "text": f"*Time advances by {' and '.join(time_str)}.*"})
    elif command == "/day":
        try:
            day_n = max(1, int(rest.strip()))
        except ValueError:
            day_n = None
        if day_n is None:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Usage: /day 3"})
        else:
            context.setdefault("chrono", {})["day"] = day_n
            if turn_events is not None:
                turn_events.append({"type": "system", "text": f"In-world day set to {day_n}."})
    elif command in ("/location", "/scene", "/loc"):
        label = rest.strip().strip('"')
        if not label:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Usage: /location Market square"})
        else:
            from engine.presence.boundary import commit_scene_with_side_effects

            info = commit_scene_with_side_effects(
                context, label, source="slash_location"
            )
            from engine.dm_sandbox import is_character_dm_session

            if is_character_dm_session(context):
                try:
                    from engine.dm_sandbox import maybe_mint_sandbox_location

                    maybe_mint_sandbox_location(context, (info or {}).get("label") or label)
                except Exception:
                    pass
            if turn_events is not None:
                shown = (info or {}).get("label") or label
                turn_events.append({"type": "system", "text": f"Scene location set to {shown}."})
    elif command == "/weekday":
        key = rest.strip().lower()
        target = _WEEKDAY_ALIASES.get(key)
        if target is None:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Usage: /weekday mon  (sun–sat)",
                })
        else:
            ch = context.setdefault("chrono", {})
            day = max(1, int(ch.get("day", 1)))
            ch["start_weekday"] = (target - (day - 1)) % 7
            if turn_events is not None:
                turn_events.append({"type": "system", "text": f"Weekday anchor set to {key.title()}."})
    elif command == "/weather":
        label = rest.strip().strip('"')
        sp = _session_prefs(context)
        sp["weather"] = label
        if turn_events is not None:
            turn_events.append({
                "type": "system",
                "text": f"Weather set to {label or '-'}." if label else "Weather cleared.",
            })
    elif command == "/chapter":
        try:
            n = max(1, min(500, int(rest.strip())))
        except ValueError:
            n = None
        if n is None:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Usage: /chapter 20  (turns per chapter)"})
        else:
            sp = _session_prefs(context)
            sp["chapter_turns"] = n
            if turn_events is not None:
                turn_events.append({"type": "system", "text": f"Chapter length set to {n} turns."})
    elif command == "/lock":
        from engine.session_locks import (
            is_location_locked,
            is_time_locked,
            pins_frozen,
            set_location_locked,
            set_time_locked,
        )

        if pins_frozen(context):
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Wait for world-state update to finish.",
                })
            return
        key = rest.strip().lower()
        if not key:
            tl = "on" if is_time_locked(context) else "off"
            ll = "on" if is_location_locked(context) else "off"
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": f"Time pin: {tl}. Location pin: {ll}. Use /lock time or /lock location.",
                })
        elif key in ("time", "clock"):
            set_time_locked(context, True)
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Time pinned (slash and Look still set the clock)."})
        elif key in ("location", "scene", "loc"):
            set_location_locked(context, True)
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Location pinned (slash and Look still set the scene)."})
        elif turn_events is not None:
            turn_events.append({"type": "system", "text": "Usage: /lock time  or  /lock location"})
    elif command == "/unlock":
        from engine.session_locks import pins_frozen, set_location_locked, set_time_locked

        if pins_frozen(context):
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Wait for world-state update to finish.",
                })
            return
        key = rest.strip().lower()
        if key in ("time", "clock"):
            set_time_locked(context, False)
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Time pin released."})
        elif key in ("location", "scene", "loc"):
            set_location_locked(context, False)
            if turn_events is not None:
                turn_events.append({"type": "system", "text": "Location pin released."})
        elif turn_events is not None:
            turn_events.append({"type": "system", "text": "Usage: /unlock time  or  /unlock location"})
