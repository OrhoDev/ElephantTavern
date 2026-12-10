"""Travel side-effects: player location stamp and occupancy turn events."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def stamp_player_on_scene_commit(context: Dict[str, Any], scene: str) -> None:
    """Update inline + SQLite ``location.current`` for the session player only."""
    scene = str(scene or "").strip()
    if not scene or not isinstance(context, dict):
        return

    from engine.context import get_active_character, is_session_player

    player = None
    for key in ("user_character", "player_character_id", "persona_id"):
        token = str(context.get(key) or "").strip()
        if not token:
            continue
        candidate = get_active_character(context, token)
        if candidate and is_session_player(candidate, context):
            player = candidate
            break
    if not player:
        for row in context.get("characters") or []:
            if isinstance(row, dict) and is_session_player(row, context):
                player = row
                break
    if not player:
        return

    player_name = str(player.get("name") or context.get("user_character") or "").strip()

    loc = player.get("location")
    if isinstance(loc, dict):
        inline_undo = ("dict", loc, "current" in loc, loc.get("current"))
        loc["current"] = scene
    else:
        inline_undo = ("replace", "location" in player, player.get("location"))
        player["location"] = {"current": scene}

    try:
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
        eid = get_entity_id_by_name(player_name, world_id=wid)
        if not eid:
            return
        sid = ensure_memory_event_id(context)
        set_attribute(
            eid,
            "location.current",
            scene,
            "text",
            source="system",
            session_id=sid,
            turn_number=int(context.get("turn_count") or 0),
        )
    except Exception:
        _undo_player_location_stamp(player, inline_undo)
        raise


def _undo_player_location_stamp(player: Dict[str, Any], inline_undo: tuple) -> None:
    kind = inline_undo[0]
    if kind == "dict":
        loc, had_current, previous_current = inline_undo[1], inline_undo[2], inline_undo[3]
        if had_current:
            loc["current"] = previous_current
        else:
            loc.pop("current", None)
        return
    if inline_undo[1]:
        player["location"] = inline_undo[2]
    else:
        player.pop("location", None)


def append_occupancy_turn_events(
    turn_events: Optional[List[Dict[str, Any]]],
    fin: Dict[str, Any],
) -> None:
    """Shared system lines for departures and arrivals."""
    if turn_events is None or not isinstance(fin, dict):
        return
    for name in fin.get("departed") or []:
        turn_events.append({"type": "system", "text": f"{name} stays behind."})
    enc = fin.get("encounter") if isinstance(fin.get("encounter"), dict) else fin
    if not isinstance(enc, dict):
        return
    if enc.get("applied"):
        for name in enc.get("names") or []:
            turn_events.append({"type": "system", "text": f"{name} is here."})
