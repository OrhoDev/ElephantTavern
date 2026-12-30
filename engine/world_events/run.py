"""One off-screen beat per Play turn, when a condition and a place agree.

Talk never runs this. The sentence is stored with the people who were
there. It is not copied into the player transcript.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from engine.prompt_overrides import resolve_section
from engine.world_events.blocks import (
    accept_model_beat,
    card_relation_rows,
    cooldown_blocks,
    fallback_sentence,
    find_event_seeds,
    select_firing_atoms,
)

DEFAULT_OFFSCREEN_EVERY_TURNS = 12

_SYSTEM = (
    "Write one or two grounded past-tense sentences describing what these two people did at the "
    "named place, naming both people and the location. Treat the facts as fixed and use any label "
    "or note only for tone (hostile or soured heat can spark a clash; cooled, faded, or warm heat "
    "stays nonviolent). Keep strictly to these two people and the given facts, as plain narration "
    "without dialogue."
)


def _prompt(seed: Dict[str, Any]) -> str:
    people = " and ".join(str(name) for name in (seed.get("people") or []))
    facts = "\n".join(
        f"- {line}" for line in (seed.get("reasons") or []) if str(line).strip()
    )
    guides = "\n".join(
        f"- {line}" for line in (seed.get("guides") or []) if str(line).strip()
    )
    extra = f"\nGuides:\n{guides}" if guides else ""
    return (
        f"People: {people}\n"
        f"Place: {seed.get('place')}\n"
        f"Facts:\n{facts}{extra}"
    )


def offscreen_interval(context: Optional[dict]) -> int:
    """How many player turns pass between off-screen checks. Default 12."""
    prefs = {}
    if isinstance(context, dict) and isinstance(context.get("session_prefs"), dict):
        prefs = context["session_prefs"]
    raw = prefs.get("offscreen_every_turns", DEFAULT_OFFSCREEN_EVERY_TURNS)
    try:
        number = int(raw)
    except (TypeError, ValueError):
        number = DEFAULT_OFFSCREEN_EVERY_TURNS
    return max(1, min(100, number))


def offscreen_enabled(context: Optional[dict]) -> bool:
    """Player switch in Look. Missing means on."""
    prefs = {}
    if isinstance(context, dict) and isinstance(context.get("session_prefs"), dict):
        prefs = context["session_prefs"]
    return prefs.get("offscreen_enabled", True) is not False


def offscreen_due(turn_number: int, interval: int, last_turn: Any) -> bool:
    if int(turn_number) < int(interval):
        return False
    if last_turn is None:
        return True
    try:
        previous = int(last_turn)
    except (TypeError, ValueError):
        return True
    return int(turn_number) - previous >= int(interval)


def _default_ask(seed: Dict[str, Any]) -> str:
    from engine.llm_router import ask_sync

    content, _prompt_tokens, _completion_tokens, _status = ask_sync(
        "world_event",
        _prompt(seed),
        system=resolve_section("world_event", _SYSTEM),
    )
    return str(content or "")


def propose_event_prose(
    seed: Dict[str, Any],
    roster_names: Sequence[str],
    *,
    ask: Optional[Callable[[Dict[str, Any]], str]] = None,
) -> str:
    """The model writes what happened from the facts. A rejected reply uses the fallback."""
    caller = ask or _default_ask
    try:
        raw = caller(seed)
    except Exception:
        raw = ""
    kept = accept_model_beat(raw, seed, roster_names)
    if kept:
        return kept
    return fallback_sentence(seed)


def _roster_people(state: Any) -> List[Dict[str, Any]]:
    roster = getattr(state, "characters", None) or {}
    people: List[Dict[str, Any]] = []
    for cid, data in roster.items():
        if not isinstance(data, dict):
            continue
        name = str(data.get("name") or cid or "").strip()
        if not name:
            continue
        held = data.get("state") if isinstance(data.get("state"), dict) else {}
        stats = held.get("stats") if isinstance(held.get("stats"), dict) else {}
        effects = held.get("status_effects") if isinstance(held.get("status_effects"), dict) else {}
        listed = held.get("conditions") if isinstance(held.get("conditions"), list) else []
        triples = data.get("relationship_triples")
        people.append({
            "name": name,
            "stats": stats,
            "status_effects": effects,
            "conditions": listed,
            "relationship_triples": triples if isinstance(triples, list) else [],
        })
    return people


def _dead_names(context: dict, state: Any) -> set:
    """Casefolded names of people ``/dead`` took out of this story."""
    from engine.presence.carried import is_dead_away

    roster = getattr(state, "characters", None) or {}
    return {
        str(data.get("name") or cid or "").strip().casefold()
        for cid, data in roster.items()
        if is_dead_away(context, data)
    }


def _player_names(context: dict) -> List[str]:
    names: List[str] = []
    for key in ("user_character_label", "user_character"):
        raw = str(context.get(key) or "").strip()
        if raw and raw not in names:
            names.append(raw)
    return names


def _scene_names(context: dict) -> List[str]:
    names: List[str] = []
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if name:
            names.append(name)
    return names


def _player_place(player_names: Sequence[str], places: Dict[str, str], context: dict) -> str:
    for name in player_names:
        for key, loc in (places or {}).items():
            if str(key).strip().casefold() == str(name).strip().casefold():
                found = str(loc or "").strip()
                if found:
                    return found
    scene = context.get("scene")
    if isinstance(scene, dict):
        return str(scene.get("name") or scene.get("location") or "").strip()
    return str(scene or "").strip()


def _stamp_rolled_places(context, rolled, *, session_id, turn_number) -> None:
    """Remember where off-screen people stepped. The player's scene is left alone."""
    from engine.memory.attributes import set_attribute
    from engine.memory.identity import get_entity_ids_by_names
    from engine.memory_store import world_id_from_context

    player_names = _player_names(context)
    scene_names = _scene_names(context)
    chosen: Dict[str, str] = {}
    for name, place in (rolled or {}).items():
        label = str(name or "").strip()
        spot = str(place or "").strip()
        if not label or not spot:
            continue
        fold = label.casefold()
        if any(str(other).strip().casefold() == fold for other in player_names):
            continue
        if any(str(other).strip().casefold() == fold for other in scene_names):
            continue
        previous = chosen.get(fold)
        if previous is None or (label != fold and previous[0] == previous[0].casefold()):
            chosen[fold] = (label, spot)
    if not chosen:
        return
    world_id = world_id_from_context(context)
    ids = get_entity_ids_by_names([pair[0] for pair in chosen.values()], world_id=world_id)
    for label, spot in chosen.values():
        entity_id = ids.get(label)
        if not entity_id:
            continue
        set_attribute(
            entity_id,
            "location.current",
            spot,
            "text",
            source="world_event",
            session_id=session_id,
            turn_number=turn_number,
        )


def run_offscreen_events(
    context: Optional[dict],
    user_input: str = "",
    *,
    ask: Optional[Callable[[Dict[str, Any]], str]] = None,
    relations: Optional[Sequence[Dict[str, Any]]] = None,
    places: Optional[Dict[str, str]] = None,
    recent: Optional[Sequence[Dict[str, Any]]] = None,
    log: Optional[Callable[..., Any]] = None,
    index: Optional[Dict[str, Any]] = None,
    rng: Any = None,
    stamp: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Authorize at most one beat. Returns a small diagnostic dict."""
    if not isinstance(context, dict):
        return {"fired": False, "reason": "no_context"}
    from engine.dm_sandbox import is_character_dm_session

    if is_character_dm_session(context):
        return {"fired": False, "reason": "character_dm"}
    systems = context.get("systems") if isinstance(context.get("systems"), dict) else {}
    if systems.get("world_events") is False or context.get("world_events") is False:
        return {"fired": False, "reason": "disabled"}
    if not offscreen_enabled(context):
        return {"fired": False, "reason": "off"}
    if context.get("combat_active"):
        return {"fired": False, "reason": "combat"}
    if str(user_input or "").lstrip().startswith("/"):
        return {"fired": False, "reason": "command"}
    raw_session = str(context.get("memory_session_id") or "").strip()
    if not raw_session and context.get("memory_event_id") in (None, ""):
        return {"fired": False, "reason": "no_session"}

    from engine.memory.identity import resolve_memory_event_id

    session_id = resolve_memory_event_id(context)
    if session_id is None:
        return {"fired": False, "reason": "no_session"}
    try:
        turn_number = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        turn_number = 0
    interval = offscreen_interval(context)
    if not offscreen_due(turn_number, interval, context.get("_offscreen_checked_turn")):
        return {
            "fired": False,
            "reason": "interval",
            "every_turns": interval,
            "turn": turn_number,
        }
    context["_offscreen_checked_turn"] = turn_number

    state = context.get("state_manager")
    people = _roster_people(state)
    roster_names = [str(person.get("name") or "") for person in people]
    if relations is None:
        from engine.memory.attributes import get_active_relations

        relations = get_active_relations(session_id, context)
    if places is None:
        from engine.location.roster import build_roster_location_map

        try:
            places = build_roster_location_map(state, context)
        except Exception:
            places = {}
    if index is None:
        from engine.location.tree import location_index_from_context

        try:
            index = location_index_from_context(context)
        except Exception:
            index = {}
    dead = _dead_names(context, state)
    people = [person for person in people if person["name"].casefold() not in dead]
    places = {k: v for k, v in (places or {}).items() if str(k).strip().casefold() not in dead}
    player_names = _player_names(context)
    scene_names = _scene_names(context)
    if rng is None:
        import random

        rng = random.Random(f"{context.get('memory_session_id')}:{turn_number}")
    from engine.world_events.places import roll_offscreen_places

    rolled = roll_offscreen_places(
        dict(places or {}),
        index,
        scene_names=scene_names,
        player_names=player_names,
        rng=rng,
    )
    if stamp is not False:
        writer_stamp = stamp or _stamp_rolled_places
        try:
            writer_stamp(context, rolled, session_id=session_id, turn_number=turn_number)
        except Exception:
            pass
    relation_rows = list(relations or [])
    relation_rows.extend(card_relation_rows(people, relation_rows))
    seeds = find_event_seeds(
        people=people,
        relations=relation_rows,
        places=rolled,
        scene_names=scene_names,
        player_names=player_names,
        player_place=_player_place(player_names, rolled, context),
        index=index,
    )
    if not seeds:
        return {"fired": False, "reason": "no_seed", "every_turns": interval}
    if recent is None:
        from engine.world_events.recall import recent_world_events

        try:
            recent = recent_world_events(int(session_id))
        except Exception:
            recent = []
    seed = next(
        (
            item for item in seeds
            if not cooldown_blocks(item["signature"], list(recent or []), turn_number)
        ),
        None,
    )
    if seed is None:
        return {"fired": False, "reason": "cooldown"}
    seed = select_firing_atoms(seed, rng)
    prose = propose_event_prose(seed, roster_names, ask=ask)
    if not prose:
        return {"fired": False, "reason": "empty"}
    writer = log
    if writer is None:
        from engine.memory.events import log_event

        writer = log_event
    event_id = writer(
        int(session_id),
        turn_number,
        "world_event",
        prose,
        extractions={
            "blocks": list(seed["blocks"]),
            "place": seed["place"],
            "signature": seed["signature"],
            "source": "world_event",
        },
        witnesses=list(seed["witnesses"]),
    )
    return {
        "fired": True,
        "event_id": event_id,
        "content": prose,
        "witnesses": list(seed["witnesses"]),
        "blocks": list(seed["blocks"]),
        "place": seed["place"],
    }
