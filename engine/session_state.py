"""Per-session character state: seeding and context helpers."""

from __future__ import annotations

from typing import Any, Dict, List

from engine.analyst_attributes import ALLOWED_EXACT_KEYS


def seed_session_roster_locations(context: Dict[str, Any]) -> int:
    """
    Write turn-0 ``location.current`` for every roster character into this session only.
    Prevents stale locations from prior saves leaking into a new play session.

    Creates missing character entities so starting cast members (not only characters
    that already exist in memory) all receive the session scene as their place.
    """
    scene = str(context.get("scene") or "").strip()
    if not scene:
        return 0

    from engine.memory_store import (
        bulk_set_attributes,
        create_entity,
        ensure_memory_event_id,
        get_entity_ids_by_names,
        world_id_from_context,
    )

    session_event_id = ensure_memory_event_id(context)
    turn = int(context.get("turn_count") or 0)
    names: List[str] = []
    for row in context.get("characters") or []:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm:
                names.append(nm)
    if not names:
        return 0

    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return 0

    name_to_eid = get_entity_ids_by_names(names, world_id=world_id)
    for nm in names:
        if nm in name_to_eid:
            continue
        name_to_eid[nm] = create_entity(nm, "character", world_id=world_id)
    if not name_to_eid:
        return 0

    changes = [
        {
            "entity_id": eid,
            "key": "location.current",
            "value": scene,
            "value_type": "text",
            "source": "system",
            "session_id": session_event_id,
            "turn_number": turn,
        }
        for eid in name_to_eid.values()
    ]
    bulk_set_attributes(changes)
    return len(changes)


def seed_session_roster_mood_reset(context: Dict[str, Any]) -> int:
    """Clear session-scoped mood/condition attrs at session start (optional baseline)."""
    from engine.memory_store import (
        bulk_set_attributes,
        ensure_memory_event_id,
        get_entity_ids_by_names,
        world_id_from_context,
    )

    session_event_id = ensure_memory_event_id(context)
    turn = int(context.get("turn_count") or 0)
    names = [
        str(row.get("name") or "").strip()
        for row in (context.get("characters") or [])
        if isinstance(row, dict) and str(row.get("name") or "").strip()
    ]
    if not names:
        return 0
    try:
        name_to_eid = get_entity_ids_by_names(names, world_id=world_id_from_context(context))
    except ValueError:
        return 0
    mood_keys = [k for k in ALLOWED_EXACT_KEYS if k.startswith("status.")]
    changes = []
    for eid in name_to_eid.values():
        for key in mood_keys:
            changes.append(
                {
                    "entity_id": eid,
                    "key": key,
                    "value": "",
                    "value_type": "text",
                    "source": "system",
                    "session_id": session_event_id,
                    "turn_number": turn,
                }
            )
    if not changes:
        return 0
    bulk_set_attributes(changes)
    return len(changes)
