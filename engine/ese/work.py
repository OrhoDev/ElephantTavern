"""ESE submodule."""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional

from engine.memory_store import create_entity, get_entity_id_by_name, world_id_from_context

def _ese_work_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """Shallow-copy context with a private roster so persist failure cannot publish."""
    from engine.secrets import SECRET_DISCOVERIES_KEY

    work = dict(context)
    work["characters"] = copy.deepcopy(context.get("characters") or [])
    if SECRET_DISCOVERIES_KEY in context:
        work[SECRET_DISCOVERIES_KEY] = copy.deepcopy(context.get(SECRET_DISCOVERIES_KEY))
    if isinstance(context.get("session_items"), list):
        work["session_items"] = copy.deepcopy(context.get("session_items"))
    if isinstance(context.get("session_locations"), list):
        work["session_locations"] = copy.deepcopy(context.get("session_locations"))
    if isinstance(context.get("session_itinerary"), list):
        work["session_itinerary"] = copy.deepcopy(context.get("session_itinerary"))
    return work


def _publish_ese_work(live: Dict[str, Any], work: Dict[str, Any]) -> None:
    """Swap applied roster/scene/combat/chrono/witnesses onto live after SQLite commit."""
    from engine.roster_merge import merge_character_roster_from_snapshot

    from engine.secrets import SECRET_DISCOVERIES_KEY

    merge_character_roster_from_snapshot(live, work)
    if isinstance(work.get("chrono"), dict):
        live["chrono"] = copy.deepcopy(work.get("chrono"))
    if "_explicit_time_skip_applied" in work:
        live["_explicit_time_skip_applied"] = copy.deepcopy(work.get("_explicit_time_skip_applied"))
    if "combat_active" in work:
        live["combat_active"] = bool(work.get("combat_active"))
    if "_turn_witnesses" in work:
        live["_turn_witnesses"] = copy.deepcopy(work.get("_turn_witnesses"))
    if SECRET_DISCOVERIES_KEY in work:
        live[SECRET_DISCOVERIES_KEY] = copy.deepcopy(work.get(SECRET_DISCOVERIES_KEY))
    if isinstance(work.get("session_items"), list):
        live["session_items"] = copy.deepcopy(work.get("session_items"))
    if isinstance(work.get("session_locations"), list):
        live["session_locations"] = copy.deepcopy(work.get("session_locations"))
    if isinstance(work.get("session_itinerary"), list):
        live["session_itinerary"] = copy.deepcopy(work.get("session_itinerary"))


def _resolve_session_entity_id(
    context: Dict[str, Any],
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[int]:
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return None
    scene = str(context.get("scene") or "").strip()
    if scene:
        eid = get_entity_id_by_name(scene, world_id=world_id, conn=conn)
        if eid:
            return eid
        return create_entity(scene, "location", world_id=world_id, conn=conn)
    sm = context.get("state_manager")
    world_name = getattr(sm, "world_name", None) if sm is not None else None
    if world_name:
        eid = get_entity_id_by_name(str(world_name), world_id=world_id, conn=conn)
        if eid:
            return eid
    return None
