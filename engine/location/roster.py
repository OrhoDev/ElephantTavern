"""Spatial context: session snapshots, site tree, travel extraction, scene commits."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.memory_store import (
    get_entity_ids_by_names,
    resolve_entity_attributes_for_context,
    world_id_from_context,
)

from engine.location.tree import loose_location_key  # noqa: F401
def location_from_attrs(attrs: Optional[Dict[str, Any]]) -> Optional[str]:
    loc = (attrs or {}).get("location.current")
    if loc is None:
        return None
    s = str(loc).strip()
    return s or None


def collect_scene_character_locations(
    scene_characters: List[dict],
    name_to_eid: Dict[str, int],
    attrs_by_eid: Dict[int, Dict[str, Any]],
) -> Dict[str, str]:
    """Map character display name -> location.current for in-scene roster."""
    out: Dict[str, str] = {}
    for char in scene_characters:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if not name:
            continue
        eid = name_to_eid.get(name)
        if not eid:
            continue
        loc = location_from_attrs(attrs_by_eid.get(eid))
        if loc:
            out[name] = loc
    return out


def build_roster_location_map(state, context: Optional[dict] = None) -> Dict[str, str]:
    """
    Map character name (display + lower) -> location.current for the full world roster.
    Used by Lane R when an off-scene character is mentioned.
    """
    roster = getattr(state, "characters", None) or {}
    names: List[str] = []
    for cid, data in roster.items():
        if not isinstance(data, dict):
            continue
        name = str(data.get("name") or cid or "").strip()
        if name:
            names.append(name)
    if not names:
        return {}
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return {}
    name_to_eid = get_entity_ids_by_names(names, world_id=world_id)
    bulk = (
        resolve_entity_attributes_for_context(list(name_to_eid.values()), context)
        if name_to_eid
        else {}
    )
    out: Dict[str, str] = {}
    for name, eid in name_to_eid.items():
        loc = location_from_attrs(bulk.get(eid))
        if not loc:
            continue
        out[name] = loc
        out[name.lower()] = loc
    return out


def lookup_roster_location(character_name: str, roster_locations: Dict[str, str]) -> Optional[str]:
    if not character_name or not roster_locations:
        return None
    direct = roster_locations.get(character_name) or roster_locations.get(character_name.lower())
    if direct:
        return direct
    low = character_name.lower()
    for key, loc in roster_locations.items():
        if key.lower() == low:
            return loc
    return None
