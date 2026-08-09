"""
Spatial context for narrator prompts: session_snapshot grouping and Lane R location suffixes.

Uses analyst-persisted location.current on characters and optional location.parent on
location entities — no acoustic adjacency tables or geographic gates.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.memory_store import get_entity_ids_by_names, resolve_entity_attributes_for_context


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

    name_to_eid = get_entity_ids_by_names(names)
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
