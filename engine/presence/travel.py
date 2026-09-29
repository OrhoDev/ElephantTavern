"""Travel side-effects: player location stamp and occupancy cycle after scene commit."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.presence.occupancy import (
    _SITE_LOCAL_INJECT_KEYS,
    drop_old_site_occupants,
    try_schedule_encounter,
)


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
        loc["current"] = scene
    else:
        player["location"] = {"current": scene}

    try:
        from engine.memory_store import (
            ensure_memory_event_id,
            get_entity_id_by_name,
            set_attribute,
            world_id_from_context,
        )

        wid = world_id_from_context(context)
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
        pass


def on_scene_committed(
    context: Dict[str, Any],
    *,
    previous: str,
    source: str,
) -> Dict[str, Any]:
    """After ``commit_scene_move``: drop inject locals at old site, run occupancy inject."""
    out: Dict[str, Any] = {"source": str(source or "").strip() or "unknown"}
    prev = str(previous or "").strip()
    if prev:
        departed = drop_old_site_occupants(context, prev)
        if departed:
            out["departed"] = departed
    context[_SITE_LOCAL_INJECT_KEYS] = []
    try:
        outcome = try_schedule_encounter(context)
    except Exception as exc:
        outcome = {"applied": False, "reason": "error", "detail": str(exc)}
    out["encounter"] = outcome
    return out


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
