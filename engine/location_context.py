"""
Spatial context for narrator prompts: session_snapshot grouping and Lane R location suffixes.

Uses analyst-persisted location.current on characters and optional location.parent on
location entities — no acoustic adjacency tables or geographic gates.

Parent is containment, not a walkable map: Kitchen is *inside* an apartment.
Occupancy uses the same tree so sibling rooms share a site and a child room
counts as belonging at its parent.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.memory_store import (
    get_entity_ids_by_names,
    resolve_entity_attributes_for_context,
    world_id_from_context,
)


def loose_location_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _canonical_node_key(node: Dict[str, Any]) -> str:
    return loose_location_key(node.get("id")) or loose_location_key(node.get("name"))


def build_location_index(locations: Optional[List[Any]]) -> Dict[str, Dict[str, Any]]:
    """Loose id/name → authored location row (id, name, parent)."""
    index: Dict[str, Dict[str, Any]] = {}
    for row in locations or []:
        if not isinstance(row, dict):
            continue
        node = {
            "id": str(row.get("id") or "").strip(),
            "name": str(row.get("name") or "").strip(),
            "parent": str(row.get("parent") or "").strip(),
        }
        if not node["id"] and not node["name"]:
            continue
        for raw in (node["id"], node["name"]):
            key = loose_location_key(raw)
            if key:
                index[key] = node
    return index


def resolve_location_node(
    label: str,
    index: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    key = loose_location_key(label)
    if not key:
        return None
    return index.get(key)


def site_key(label: str, index: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    """Root of the containment tree for ``label``.

    A leaf with no parent is its own site (Crossing Gate). A room under a
    building shares that building's site with its siblings, and with the
    parent node itself. Unauthored labels stay themselves — exact match only.
    """
    raw = str(label or "").strip()
    if not raw:
        return ""
    index = index or {}
    node = resolve_location_node(raw, index)
    if not node:
        return loose_location_key(raw)

    seen: set[str] = set()
    current = node
    while True:
        ck = _canonical_node_key(current)
        if not ck or ck in seen:
            return ck or loose_location_key(raw)
        seen.add(ck)
        parent_raw = current.get("parent") or ""
        if not parent_raw:
            return ck
        parent = resolve_location_node(parent_raw, index)
        if not parent:
            return loose_location_key(parent_raw)
        current = parent


def same_site(
    a: str,
    b: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    left = site_key(a, index)
    right = site_key(b, index)
    return bool(left) and left == right


def belongs_at_site(
    whereabouts: str,
    scene: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    """True when ``whereabouts`` is the current site or a room inside it."""
    if not str(whereabouts or "").strip() or not str(scene or "").strip():
        return False
    return same_site(whereabouts, scene, index)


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


def _parent_for_location(location: str, parent_map: Dict[str, str]) -> str:
    return str(parent_map.get(str(location or "").strip().lower()) or "").strip()


def build_session_snapshot_text(
    scene: str,
    scene_characters: List[dict],
    char_locations: Dict[str, str],
    parent_map: Optional[Dict[str, str]] = None,
) -> str:
    """
    Build <session_snapshot> body.

    Simple case (no per-character locations): # CURRENT LOCATION + scene.
    Multi-room case: Active Location (shared parent when known) + per-character lines.
    """
    scene_clean = (scene or "").strip() or "unspecified"
    parent_map = parent_map or {}

    if not char_locations:
        return f"# CURRENT LOCATION\n{scene_clean}"

    entries: List[tuple[str, str]] = []
    for char in scene_characters:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if not name:
            continue
        loc = char_locations.get(name) or scene_clean
        entries.append((name, loc))

    if not entries:
        return f"# CURRENT LOCATION\n{scene_clean}"

    distinct = {loc for _, loc in entries}
    if len(distinct) <= 1:
        only = next(iter(distinct), scene_clean)
        return f"# CURRENT LOCATION\n{only}"

    parents = {_parent_for_location(loc, parent_map) for loc in distinct}
    parents.discard("")
    shared_parent = next(iter(parents)) if len(parents) == 1 else ""

    lines: List[str] = []
    lines.append(f"Active Location: {shared_parent or scene_clean}")
    for name, loc in entries:
        lines.append(f"- {name} is currently in the {loc}.")
    return "\n".join(lines)


def off_scene_location_clause(location: Optional[str]) -> str:
    if location:
        return f" (not in scene; at {location})"
    return " (not in scene; reference only)"
