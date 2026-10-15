"""Inject scene arrivals when the analyst places an off-cast NPC in the live scene.

Occupancy covers player travel to a site's locals. This covers the inverse:
the analyst sets ``location.current`` to the live scene while the player stays
put, and the turn names that person. ``spawn_entity`` remains Python-owned.
Arrival verbs do not spawn anyone.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from engine.analyst.extract import _entity_named_in_text
from engine.location import same_location_label
from engine.presence.roster import is_entity_in_active_scene, resolve_world_entity_key


def _allow_spawn(context: Dict[str, Any], *tokens: Any) -> None:
    allowed = context.setdefault("_turn_allowed_spawns", [])
    if not isinstance(allowed, list):
        return
    for raw in tokens:
        low = str(raw or "").strip().lower()
        if low and low not in allowed:
            allowed.append(low)


def _spawn_op(world_key: str, *, evidence: str) -> Dict[str, Any]:
    return {
        "type": "spawn_entity",
        "entity_id": world_key,
        "confidence": 0.9,
        "evidence": evidence,
        "source": "python_heuristic",
    }


def _arrivals_from_location_extracts(
    extractions: List[Dict[str, Any]],
    context: Dict[str, Any],
    message: str,
) -> List[Dict[str, Any]]:
    """Analyst ``location.current`` → live scene for an off-cast world NPC."""
    scene = context.get("scene")
    if not scene:
        return []
    lower = str(message or "").lower()
    ops: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for ext in extractions or []:
        if not isinstance(ext, dict):
            continue
        if str(ext.get("type") or "").strip() != "attribute":
            continue
        if str(ext.get("attribute") or "").strip() != "location.current":
            continue
        new_loc = str(ext.get("new_value") or "").strip()
        if not new_loc or not same_location_label(scene, new_loc):
            continue
        entity_name = str(ext.get("entity") or "").strip()
        if not entity_name:
            continue
        world_key = resolve_world_entity_key(entity_name, context)
        if not world_key or is_entity_in_active_scene(world_key, context):
            continue
        if not _entity_named_in_text(entity_name, lower):
            # Allow world-key / display alias match via resolve; still require
            # the turn text to name the person so milestones alone do not summon.
            display = entity_name
            sm = context.get("state_manager")
            if sm is not None:
                data = sm.get_character(world_key)
                if isinstance(data, dict):
                    display = str(data.get("name") or entity_name)
            if not _entity_named_in_text(display, lower):
                continue
        low = world_key.lower()
        if low in seen:
            continue
        seen.add(low)
        _allow_spawn(context, world_key, entity_name)
        # Arriving *into* the witnessed scene — not an off-screen mood stamp.
        if ext.get("flag") == "witness_blocked":
            ext.pop("flag", None)
            ext.pop("committed", None)
        ops.append(_spawn_op(world_key, evidence="analyst_location_arrival"))
    return ops


def maybe_inject_scene_arrival(
    message: str,
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    rows = list(extractions or [])
    if not isinstance(context, dict):
        return rows
    existing = {
        str(e.get("entity_id") or "").strip().lower()
        for e in rows
        if isinstance(e, dict) and str(e.get("type") or "") == "spawn_entity"
    }
    for op in _arrivals_from_location_extracts(rows, context, message):
        eid = str(op.get("entity_id") or "").strip().lower()
        if not eid or eid in existing:
            continue
        rows.append(op)
        existing.add(eid)
    return rows
