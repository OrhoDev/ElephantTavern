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


_MAX_SESSION_LOCATIONS = 40
_INTERIOR_ROOM_KEYS = frozenset({
    "bathroom", "restroom", "washroom", "toilet", "lavatory",
    "mensroom", "ladiesroom", "hallway", "corridor", "stairwell",
    "stairs", "closet", "booth", "backroom", "kitchenette",
    "balcony", "porch", "lobby",
})
_NEW_SITE_HINTS = (
    "diner", "cafe", "café", "restaurant", "burger", "bar", "pub",
    "joint", "shop", "store", "mall", "market", "clinic", "hospital",
    "station", "street", "sidewalk", "alley", "park", "lot", "plaza",
)


def _session_location_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").strip().lower()).strip("-")[:48]
    return f"session:{slug or 'place'}"


def _is_interior_room(label: str) -> bool:
    key = loose_location_key(label)
    if not key:
        return False
    if key in _INTERIOR_ROOM_KEYS:
        return True
    return any(room in key for room in _INTERIOR_ROOM_KEYS)


def _is_new_site_label(label: str) -> bool:
    low = str(label or "").lower()
    for hint in _NEW_SITE_HINTS:
        if re.search(rf"\b{re.escape(hint)}\b", low):
            return True
    return False


def location_index_from_context(context: Optional[dict] = None) -> Dict[str, Dict[str, Any]]:
    """Authored catalog plus this session's invented everyday places."""
    ctx = context or {}
    sm = ctx.get("state_manager")
    authored = getattr(sm, "locations", None) if sm is not None else None
    if not authored and isinstance(ctx.get("locations"), list):
        authored = ctx.get("locations")
    index = build_location_index(authored)
    session_rows = ctx.get("session_locations") if isinstance(ctx.get("session_locations"), list) else []
    extras: List[Dict[str, Any]] = []
    for row in session_rows:
        if not isinstance(row, dict):
            continue
        name_key = loose_location_key(row.get("name"))
        id_key = loose_location_key(row.get("id"))
        if (name_key and name_key in index) or (id_key and id_key in index):
            continue
        extras.append(row)
    if extras:
        index = build_location_index(list(authored or []) + extras)
    return index


def register_session_location(
    context: Optional[dict],
    label: str,
    *,
    parent: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Keep a sane diner/bathroom on the session map without writing ``locations.json``.

    Authored catalog names win. Everyday interiors nest under the current scene;
    diners, streets, and other venues become their own site. Occupancy still only
    injects catalogued occupants.
    """
    from engine.analyst_attributes import is_location_value_sane

    if not isinstance(context, dict):
        return None
    name = _normalize_travel_label(label)
    if not name or not is_location_value_sane(name):
        return None
    if len(name.split()) > 8:
        return None
    key = loose_location_key(name)
    if not key or key in _GENERIC_PLACE_LABELS:
        return None
    if name[:1].islower():
        name = name[:1].upper() + name[1:]

    index = location_index_from_context(context)
    existing = resolve_location_node(name, index)
    if existing:
        return existing

    scene = str(context.get("scene") or "").strip()
    parent_label = str(parent or "").strip()
    if not parent_label and _is_interior_room(name) and not _is_new_site_label(name):
        if scene and loose_location_key(scene) != key:
            parent_label = scene
    if parent_label and loose_location_key(parent_label) == key:
        parent_label = ""
    if parent_label and not resolve_location_node(parent_label, index):
        parent_node = register_session_location(context, parent_label, parent="")
        if parent_node:
            parent_label = str(parent_node.get("name") or parent_label).strip()
        index = location_index_from_context(context)
        existing = resolve_location_node(name, index)
        if existing:
            return existing

    row = {
        "id": _session_location_id(name),
        "name": name,
        "parent": parent_label,
    }
    rows = [r for r in (context.get("session_locations") or []) if isinstance(r, dict)]
    rows = [
        r for r in rows
        if loose_location_key(r.get("id")) != loose_location_key(row["id"])
        and loose_location_key(r.get("name")) != key
    ]
    rows.append(row)
    context["session_locations"] = rows[-_MAX_SESSION_LOCATIONS:]
    return row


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


_LOCATION_MOVE_RE = re.compile(
    r"(?ix)"
    r"\b(?:"
    r"enter(?:s|ed|ing)?"
    r"|walk(?:s|ed|ing)?\s+(?:in(?:to)?|to)"
    r"|head(?:s|ed|ing)?\s+(?:in(?:to)?|to|for)"
    r"|go(?:es)?\s+(?:in(?:to)?|to)"
    r"|went\s+(?:in(?:to)?|to)"
    r"|duck(?:s|ed|ing)?\s+into"
    r"|slip(?:s|ped|ping)?\s+into"
    r"|step(?:s|ped|ping)?\s+into"
    r"|arrive(?:s|d)?\s+(?:at|in)"
    r")\s+"
    r"(?:the\s+|a\s+|an\s+)?"
    r"([^\n,.!?]{2,80})"
)
_PLACE_NOUN_RE = re.compile(
    r"(?ix)\b("
    r"bathrooms?|restrooms?|washrooms?|diners?|cafes?|cafés?|"
    r"restaurants?|burger\s+joints?|bars?|pubs?|alleys?|sidewalks?|"
    r"booths?|parking\s+lots?"
    r")\b"
)
_INVITATION_RE = re.compile(
    r"(?ix)\b(?:"
    r"next\s+(?:week|month|year|morning|evening|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"tomorrow|someday|later\s+this|would\s+you\s+like|should\s+be\s+free"
    r")\b"
)
_GENERIC_PLACE_LABELS = frozenset({
    "here", "there", "it", "this", "that", "place", "room", "area", "scene",
    "position", "spot", "way", "inside", "outside", "sleep", "hell", "work",
    "bed", "war", "pieces",
})


def _normalize_travel_label(raw: str) -> str:
    s = re.sub(r"\s+", " ", str(raw or "")).strip(" \t\"'`")
    s = re.split(r"\b(?:because|so that|and then|while)\b", s, maxsplit=1)[0].strip()
    return s.strip(" .,-")


def extract_explicit_location_label(
    text: str,
    context: Optional[dict] = None,
) -> Optional[str]:
    """Player/narration travel language → a place label, or None."""
    from engine.analyst_attributes import is_location_value_sane

    blob = str(text or "").strip()
    if not blob:
        return None
    for m in _LOCATION_MOVE_RE.finditer(blob):
        captured = _normalize_travel_label(m.group(1))
        if not captured or not is_location_value_sane(captured):
            continue
        nearby = blob[m.start(): min(len(blob), m.end() + 48)]
        if _INVITATION_RE.search(captured) or _INVITATION_RE.search(nearby):
            continue
        key = loose_location_key(captured)
        if not key or key in _GENERIC_PLACE_LABELS:
            continue
        index = location_index_from_context(context)
        node = resolve_location_node(captured, index) if index else None
        if not node and captured.lower().startswith("the "):
            node = resolve_location_node(captured[4:], index) if index else None
        if node:
            return str(node.get("name") or node.get("id") or captured).strip() or captured
        if captured[:1].islower():
            captured = captured[:1].upper() + captured[1:]
        return captured
    return None


def turn_establishes_place(
    text: str,
    context: Optional[dict] = None,
) -> Optional[str]:
    """Travel language or an everyday place noun that is not the current scene."""
    label = extract_explicit_location_label(text, context)
    if label:
        return label
    blob = str(text or "").strip()
    if not blob or _INVITATION_RE.search(blob):
        return None
    scene_key = loose_location_key((context or {}).get("scene") if isinstance(context, dict) else "")
    for m in _PLACE_NOUN_RE.finditer(blob):
        raw = _normalize_travel_label(m.group(1))
        key = loose_location_key(raw)
        if key and key != scene_key:
            if raw[:1].islower():
                raw = raw[:1].upper() + raw[1:]
            return raw
    return None


def commit_scene_move(context: Optional[dict], label: str) -> Optional[Dict[str, Any]]:
    """Single scene writer for travel language and ``/location``.

    Registers a session node, sets ``context['scene']``, and stamps every
    roster ``location.current``. Returns move info or None when the scene
    already matches. Does not interpret travel verbs — callers pass a label.
    """
    if not isinstance(context, dict):
        return None
    label = str(label or "").strip()
    if not label:
        return None
    node = register_session_location(context, label)
    if node:
        label = str(node.get("name") or label).strip() or label
    previous = str(context.get("scene") or "").strip()
    if previous and loose_location_key(previous) == loose_location_key(label):
        return None
    context["scene"] = label
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        loc = char.get("location")
        if isinstance(loc, dict):
            loc["current"] = label
        else:
            char["location"] = {"current": label}
    try:
        from engine.context.session_persist import seed_session_roster_locations

        seed_session_roster_locations(context)
    except Exception:
        pass
    return {"label": label, "previous": previous}


def apply_explicit_location_move(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
) -> Optional[Dict[str, Any]]:
    """Move live ``scene`` when travel language is unambiguous.

    Occupancy runs after this so a new diner is a new site, not ``same_site``.
    """
    if not isinstance(context, dict):
        return None
    label = extract_explicit_location_label(
        f"{user_input or ''}\n{narration or ''}",
        context,
    )
    if not label:
        return None
    return commit_scene_move(context, label)
