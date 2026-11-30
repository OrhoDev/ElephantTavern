"""Roll an off-screen place only along the authored place tree.

A person can stay, step into the parent site, a sibling room, or a room
inside their site. Another root site is not a step they can take.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

from engine.location.tree import loose_location_key, resolve_location_node


def _add(names: List[str], node: Optional[Dict[str, Any]]) -> None:
    if not isinstance(node, dict):
        return
    label = str(node.get("name") or node.get("id") or "").strip()
    if label and label not in names:
        names.append(label)


def _unique_nodes(index: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[int] = set()
    nodes: List[Dict[str, Any]] = []
    for node in (index or {}).values():
        if not isinstance(node, dict):
            continue
        marker = id(node)
        if marker in seen:
            continue
        seen.add(marker)
        nodes.append(node)
    return nodes


def reachable_place_names(label: str, index: Optional[Dict[str, Dict[str, Any]]]) -> List[str]:
    """Places one step from ``label`` on the containment tree."""
    raw = str(label or "").strip()
    if not raw:
        return []
    catalog = index or {}
    node = resolve_location_node(raw, catalog)
    if not node:
        return [raw]
    names: List[str] = []
    _add(names, node)
    parent_raw = str(node.get("parent") or "").strip()
    parent = resolve_location_node(parent_raw, catalog) if parent_raw else None
    if parent:
        _add(names, parent)
        parent_keys = {
            loose_location_key(parent.get("name")),
            loose_location_key(parent.get("id")),
        }
        parent_keys.discard("")
        for other in _unique_nodes(catalog):
            if loose_location_key(other.get("parent")) in parent_keys:
                _add(names, other)
        return names
    self_keys = {
        loose_location_key(node.get("name")),
        loose_location_key(node.get("id")),
    }
    self_keys.discard("")
    for other in _unique_nodes(catalog):
        if loose_location_key(other.get("parent")) in self_keys:
            _add(names, other)
    return names


def _display_places(places: Dict[str, str]) -> List[tuple]:
    """One row per person, preferring the cased display name."""
    chosen: Dict[str, str] = {}
    labels: Dict[str, str] = {}
    for key, place in (places or {}).items():
        name = str(key or "").strip()
        if not name:
            continue
        fold = name.casefold()
        current = labels.get(fold)
        if current is None or (name != name.casefold() and current == current.casefold()):
            labels[fold] = name
            chosen[fold] = str(place or "").strip()
    return [(labels[fold], chosen[fold]) for fold in labels]


def _is_named(name: str, group: Iterable[str]) -> bool:
    fold = str(name or "").strip().casefold()
    return bool(fold) and any(str(other or "").strip().casefold() == fold for other in group or [])


def roll_offscreen_places(
    places: Dict[str, str],
    index: Optional[Dict[str, Dict[str, Any]]],
    *,
    scene_names: Sequence[str],
    player_names: Sequence[str],
    rng: Any,
) -> Dict[str, str]:
    """Move people who are not here. People in the room stay put."""
    rolled: Dict[str, str] = {}
    for name, place in _display_places(places):
        if not place or _is_named(name, scene_names) or _is_named(name, player_names):
            chosen = place
        else:
            options = reachable_place_names(place, index)
            chosen = rng.choice(options) if options else place
        rolled[name] = chosen
        rolled[name.casefold()] = chosen
    return rolled
