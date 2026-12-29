"""Spatial context: session snapshots, site tree, travel extraction, scene commits."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


from engine.location.tree import (
    location_index_from_context,
    loose_location_key,
    resolve_location_node,
)
def _parent_for_location(location: str, parent_map: Dict[str, str]) -> str:
    return str(parent_map.get(str(location or "").strip().lower()) or "").strip()


def split_arrivals(
    scene: str, char_locations: Dict[str, str], index: Dict[str, Dict[str, Any]]
) -> tuple[Dict[str, str], Dict[str, str]]:
    """``(places, came_from)`` for the people on stage.

    Being on stage wins over a stored place somewhere else: ``/spawn`` or the story
    brought them here, and nothing wrote that down yet.
    """
    from engine.location.tree import same_site

    places: Dict[str, str] = {}
    came_from: Dict[str, str] = {}
    for name, place in char_locations.items():
        elsewhere = bool(scene) and resolve_location_node(place, index) and not same_site(place, scene, index)
        (came_from if elsewhere else places)[name] = place
    return places, came_from


def build_session_snapshot_text(
    scene: str,
    scene_characters: List[dict],
    char_locations: Dict[str, str],
    parent_map: Optional[Dict[str, str]] = None,
) -> str:
    """
    Build <session_snapshot> body.

    Simple case (no per-character locations): # WHERE THIS BEAT OPENED + scene.
    Multi-room case: Active Location (shared parent when known) + per-character lines.
    """
    scene_clean = (scene or "").strip() or "unspecified"
    parent_map = parent_map or {}

    if not char_locations:
        return f"# WHERE THIS BEAT OPENED\n{scene_clean}"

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
        return f"# WHERE THIS BEAT OPENED\n{scene_clean}"

    distinct = {loc for _, loc in entries}
    if len(distinct) <= 1:
        only = next(iter(distinct), scene_clean)
        return f"# WHERE THIS BEAT OPENED\n{only}"

    parents = {_parent_for_location(loc, parent_map) for loc in distinct}
    parents.discard("")
    shared_parent = next(iter(parents)) if len(parents) == 1 else ""

    lines: List[str] = []
    lines.append(f"Active Location: {shared_parent or scene_clean}")
    for name, loc in entries:
        lines.append(f"- {name} is currently in the {loc}.")
    return "\n".join(lines)


def format_location_display(
    label: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    sep: str = ", ",
) -> str:
    """UI label: ``Parent, Sublocation`` when ``label`` is a nested room.

    Root sites and unauthored free-text labels return unchanged.
    """
    raw = str(label or "").strip()
    if not raw:
        return ""
    index = index or {}
    node = resolve_location_node(raw, index)
    if not node:
        return raw
    child_name = str(node.get("name") or raw).strip() or raw
    parent_raw = str(node.get("parent") or "").strip()
    if not parent_raw:
        return child_name
    parent = resolve_location_node(parent_raw, index)
    if parent:
        parent_name = str(parent.get("name") or parent_raw).strip() or parent_raw
    else:
        parent_name = parent_raw
    if not parent_name or loose_location_key(parent_name) == loose_location_key(child_name):
        return child_name
    return f"{parent_name}{sep}{child_name}"

def scene_display_from_context(context: Optional[dict] = None) -> str:
    """Formatted current scene for HUD (parent, room when nested)."""
    ctx = context or {}
    scene = str(ctx.get("scene") or "").strip()
    if not scene:
        return ""
    return format_location_display(scene, location_index_from_context(ctx))


def off_scene_location_clause(location: Optional[str]) -> str:
    if location:
        return f" (not in scene; at {location})"
    return " (not in scene; reference only)"
