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
# Bathroom/door/booth of a site — never a HUD scene transfer.
_THRESHOLD_KEYS = frozenset({
    "door", "doorway", "entrance", "foyer", "threshold",
    "frontdoor", "backdoor",
})
_FIXTURE_ROOM_KEYS = frozenset({
    "bathroom", "restroom", "washroom", "toilet", "lavatory",
    "mensroom", "ladiesroom", "hallway", "corridor", "stairwell",
    "stairs", "closet", "booth", "backroom",
    "balcony", "porch", "lobby",
}) | _THRESHOLD_KEYS
# Named rooms the player can occupy. Occupancy still uses the parent site.
_HABITABLE_ROOM_KEYS = frozenset({
    "kitchen", "bedroom", "livingroom", "diningroom", "attic", "basement",
    "cellar", "kitchenette", "office", "study",
})
_INTERIOR_ROOM_KEYS = _FIXTURE_ROOM_KEYS | _HABITABLE_ROOM_KEYS
_NEW_SITE_HINTS = (
    "diner", "cafe", "café", "restaurant", "burger", "bar", "pub",
    "joint", "shop", "store", "mall", "market", "clinic", "hospital",
    "station", "street", "sidewalk", "alley", "park", "lot", "plaza",
    "venue", "club", "gig", "stage", "theater", "theatre", "arena",
    "auditorium", "gallery", "lounge", "warehouse", "garage",
)
_DWELLING_HINTS = ("house", "home", "apartment", "flat", "condo")
_SITE_HINTS = _NEW_SITE_HINTS + _DWELLING_HINTS
# Landmarks you pass, not sites you arrive at.
_WAYPOINT_KEYS = frozenset({
    "signpost", "lamppost", "streetlight", "mailbox", "crosswalk",
    "stoplight", "trafficlight", "hydrant",
})
_TRANSIT_PHRASES = (
    "on the way", "on their way", "on our way", "on his way", "on her way",
    "en route", "way back", "heading back", "along the way",
)
_DEST_AFTER_TRANSIT_RE = re.compile(
    r"(?ix)\b(?:on\s+the\s+way\s+(?:back\s+)?to|back\s+to|en\s+route\s+to)\s+"
    r"(?:the\s+|a\s+|an\s+)?(.+)$"
)


def _session_location_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").strip().lower()).strip("-")[:48]
    return f"session:{slug or 'place'}"


def _is_interior_room(label: str) -> bool:
    """True for a room or door of a site, not for the site itself.

    Short threshold words match the whole label (or ``*door``) so
    "entrance of the mall" still counts as arriving at a mall.
    """
    key = loose_location_key(label)
    if not key or key in {"outdoor", "outdoors", "outside"}:
        return False
    if key in _INTERIOR_ROOM_KEYS:
        return True
    if key.endswith("door") and not key.startswith("out"):
        return True
    for room in _INTERIOR_ROOM_KEYS - _THRESHOLD_KEYS:
        if len(room) >= 5 and room in key:
            return True
    return False


def location_is_room_or_threshold(label: str) -> bool:
    """Public: bathrooms, doors, kitchens, booths — interior of a site."""
    return _is_interior_room(label)


def location_is_fixture_or_threshold(label: str) -> bool:
    """True for doors/bathrooms/booths — not a HUD scene transfer."""
    key = loose_location_key(label)
    if not key or key in {"outdoor", "outdoors", "outside"}:
        return False
    if key in _FIXTURE_ROOM_KEYS:
        return True
    if key.endswith("door") and not key.startswith("out"):
        return True
    for room in _FIXTURE_ROOM_KEYS - _THRESHOLD_KEYS:
        if len(room) >= 5 and room in key:
            return True
    return False


def _is_habitable_room(label: str) -> bool:
    """True for kitchen/bedroom/office — HUD-updating rooms of a site."""
    key = loose_location_key(label)
    if not key:
        return False
    if key in _HABITABLE_ROOM_KEYS:
        return True
    for room in _HABITABLE_ROOM_KEYS:
        if len(room) >= 5 and room in key:
            return True
    return False


def _containment_parent_for_interior(name: str, context: dict) -> str:
    """Nest a room under the current *site*, not under a sibling room.

    Kitchen inside House stays ``House, Kitchen``. Office → Bedroom must not
    become ``My Office, Bedroom`` — that keeps the HUD on the room they left.
    """
    scene = str(context.get("scene") or "").strip()
    if not scene or loose_location_key(scene) == loose_location_key(name):
        return ""
    if not _is_habitable_room(name):
        return scene
    index = location_index_from_context(context)
    scene_node = resolve_location_node(scene, index)
    scene_parent = str((scene_node or {}).get("parent") or "").strip()
    if scene_parent:
        return scene_parent
    if _is_habitable_room(scene):
        return ""
    return scene


def _is_transit_landmark(label: str) -> bool:
    """True for a signpost / 'on the way' fragment — not a destination site."""
    raw = str(label or "").strip()
    if not raw:
        return False
    low = raw.lower()
    if any(phrase in low for phrase in _TRANSIT_PHRASES):
        return True
    key = loose_location_key(raw)
    if key in _WAYPOINT_KEYS:
        return True
    for wp in _WAYPOINT_KEYS:
        if len(wp) >= 6 and wp in key:
            return True
    return False


def _destination_from_transit_label(label: str) -> str:
    """If a waypoint phrase still names where they are going, return that site."""
    m = _DEST_AFTER_TRANSIT_RE.search(str(label or ""))
    if not m:
        return ""
    return _normalize_travel_label(m.group(1))


def should_skip_location_transfer(
    label: str,
    context: Optional[dict] = None,
) -> bool:
    """True when ``label`` is the current site, a bathroom/door, or a waypoint.

    Habitable rooms (kitchen, bedroom, office) *do* update the HUD scene.
    Occupancy still treats sibling rooms as the same parent site.
    """
    if location_is_fixture_or_threshold(label) or _is_transit_landmark(label):
        return True
    ctx = context if isinstance(context, dict) else None
    scene = str((ctx or {}).get("scene") or "").strip()
    if not scene:
        return False
    if same_location_label(label, scene):
        return True
    return _same_kind_of_venue(label, scene)


def _is_new_site_label(label: str) -> bool:
    low = str(label or "").lower()
    for hint in _SITE_HINTS:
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

    Authored catalog names win. Everyday interiors nest under the current *site*
    (sibling rooms share that parent so the HUD does not stay on the old room);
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
    if not _label_is_acceptable_destination(name, context):
        return None

    parent_label = str(parent or "").strip()
    if not parent_label and _is_interior_room(name) and not _is_new_site_label(name):
        parent_label = _containment_parent_for_interior(name, context)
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
    r"|walk(?:s|ed|ing)?\s+(?:back\s+)?(?:in(?:to)?|to)"
    r"|head(?:s|ed|ing)?\s+(?:back\s+)?(?:into|to|for|out(?:\s+to)?)"
    r"|go(?:es)?\s+(?:back\s+)?(?:in(?:to)?|to)"
    r"|went\s+(?:back\s+)?(?:in(?:to)?|to)"
    r"|run(?:s|ning)?\s+(?:back\s+)?(?:in(?:to)?|to|for|toward|towards)"
    r"|ran\s+(?:back\s+)?(?:in(?:to)?|to|for|toward|towards)"
    r"|flee(?:s|ing)?\s+(?:back\s+)?(?:in(?:to)?|to|toward|towards)"
    r"|fled\s+(?:back\s+)?(?:in(?:to)?|to|toward|towards)"
    r"|sprint(?:s|ed|ing)?\s+(?:back\s+)?(?:in(?:to)?|to|for|toward|towards)"
    r"|trek(?:s|ed|ing)?\s+(?:to|for|toward|towards)"
    r"|leave(?:s|ing)?\s+for"
    r"|left\s+for"
    r"|set(?:s|ting)?\s+(?:out|off)\s+for"
    r"|depart(?:s|ed|ing)?\s+(?:for|to)"
    r"|drive(?:s|ing)?\s+(?:to|toward|towards)"
    r"|drove\s+(?:to|toward|towards)"
    r"|make(?:s|ing)?\s+(?:my|his|her|their|our)\s+way\s+to"
    r"|made\s+(?:my|his|her|their|our)\s+way\s+to"
    r"|make(?:s|ing)?\s+for"
    r"|made\s+for"
    r"|return(?:s|ed|ing)?\s+to"
    r"|duck(?:s|ed|ing)?\s+into"
    r"|slip(?:s|ped|ping)?\s+into"
    r"|step(?:s|ped|ping)?\s+into"
    r"|arrive(?:s|d)?\s+(?:at|in)"
    r"|get(?:s|ting)?\s+to"
    r"|got\s+to"
    r"|make(?:s|it|ing)?\s+it\s+to"
    r"|made\s+it\s+to"
    r"|reach(?:es|ed|ing)?\s+(?:at|in|the)?"
    r"|pull(?:s|ed|ing)?\s+up\s+(?:at|to|in|outside)"
    r"|park(?:s|ed|ing)?\s+(?:at|in|outside|near|by)"
    r"|show(?:s|ed|ing)?\s+up\s+(?:at|to|in)"
    r")\s+"
    r"(?:the\s+|a\s+|an\s+)?"
    r"([^\n,.!?]{2,80})"
)
_TRAVEL_NEGATION_RE = re.compile(
    r"(?ix)(?:"
    r"\b(?:didn'?t|don'?t|doesn'?t|won'?t|never|not)\s+(?:even\s+)?(?:go|head|make|drive|walk|run)\b"
    r"|\beven\s+if\s+(?:we\s+)?didn'?t\s+go\b"
    r")"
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
_ABSTRACT_SITE_NOUNS = frozenset({
    "moment", "silence", "pause", "sound", "efficiency", "beat",
    "time", "breath", "look", "glance", "air", "presence",
    # Idiom destinations after travel-ish prepositions ("head in X", "arrive in X").
    "rebellion", "disbelief", "love", "anger", "frustration", "protest",
    "agreement", "confusion", "panic", "despair", "delight", "horror",
    "awe", "wonder", "shock", "surprise", "tears", "laughter", "earnest",
    "earnestness", "character", "secret", "secrets", "trouble", "pain",
    "sorrow", "grief", "joy", "rage", "fury", "defiance", "denial",
})
_DEST_PREPOSITIONS = frozenset({"of", "to", "for", "with", "from"})
_PLACE_HEAD_WORDS = frozenset(
    tuple(h.replace("café", "cafe") for h in _SITE_HINTS)
    + (
        "bathroom", "restroom", "washroom", "toilet", "lavatory",
        "hallway", "corridor", "stairwell", "stairs", "closet", "booth",
        "backroom", "balcony", "porch", "lobby", "door", "doorway",
        "entrance", "foyer", "threshold", "kitchen", "bedroom",
        "attic", "basement", "cellar", "kitchenette", "office", "study",
        "cafe", "café",
    )
)
_MULTI_PLACE_HEADS = (
    ("living", "room"),
    ("dining", "room"),
    ("burger", "joint"),
    ("parking", "lot"),
    ("coffee", "shop"),
    ("practice", "room"),
    ("green", "room"),
)


def _normalize_travel_label(raw: str) -> str:
    s = re.sub(r"\s+", " ", str(raw or "")).strip(" \t\"'`")
    s = re.split(r"\b(?:because|so that|and then|while)\b", s, maxsplit=1)[0].strip()
    return s.strip(" .,-")


def _token_head_key(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(word or "").lower())


def _trim_to_place_head(label: str) -> str:
    """Keep the prefix through the first place-head noun; otherwise the original."""
    words = str(label or "").split()
    if not words:
        return ""
    for i, word in enumerate(words):
        if i + 1 < len(words):
            pair = (_token_head_key(word), _token_head_key(words[i + 1]))
            if pair in _MULTI_PLACE_HEADS:
                return " ".join(words[: i + 2])
        if _token_head_key(word) in _PLACE_HEAD_WORDS:
            return " ".join(words[: i + 1])
    return str(label or "").strip()


def _is_short_proper_noun_site(label: str) -> bool:
    tokens = [_token_head_key(t) for t in str(label or "").split() if _token_head_key(t)]
    if not 1 <= len(tokens) <= 3:
        return False
    if any(t in _DEST_PREPOSITIONS for t in tokens):
        return False
    if any(t in _ABSTRACT_SITE_NOUNS or t in _GENERIC_PLACE_LABELS for t in tokens):
        return False
    return True


def _label_is_acceptable_destination(
    label: str,
    context: Optional[dict] = None,
) -> bool:
    """True for catalog/session hits, allowlisted rooms/venues/dwellings, or a short site name."""
    raw = str(label or "").strip()
    if not raw:
        return False
    index = location_index_from_context(context)
    node = resolve_location_node(raw, index) if index else None
    if not node and raw.lower().startswith("the "):
        node = resolve_location_node(raw[4:], index) if index else None
    if node:
        return True
    if _is_interior_room(raw) or _is_new_site_label(raw):
        return True
    return _is_short_proper_noun_site(raw)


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
        ctx_before = blob[max(0, m.start() - 36): m.start()]
        local = blob[m.start(): min(len(blob), m.end() + 12)]
        if _TRAVEL_NEGATION_RE.search(ctx_before + local):
            continue
        captured = _normalize_travel_label(m.group(1))
        dest = _destination_from_transit_label(captured)
        if dest:
            captured = dest
        if not captured or not is_location_value_sane(captured):
            continue
        nearby = blob[m.start(): min(len(blob), m.end() + 48)]
        if _INVITATION_RE.search(captured) or _INVITATION_RE.search(nearby):
            continue
        if _is_transit_landmark(captured):
            continue
        captured = _trim_to_place_head(captured)
        if not captured:
            continue
        # "head out the door and trek to X" — the greedy capture swallows
        # the later verb. Resume after the threshold noun.
        cap_key = loose_location_key(captured)
        if cap_key in _THRESHOLD_KEYS or (
            cap_key.endswith("door") and not cap_key.startswith("out")
        ):
            window = blob[m.start():]
            idx = window.lower().find(str(captured).strip().lower())
            leftover = window[idx + len(str(captured).strip()):] if idx >= 0 else ""
            if leftover and len(leftover) < len(blob):
                nested = extract_explicit_location_label(leftover, context)
                if nested:
                    return nested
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
        if not _label_is_acceptable_destination(captured, context):
            continue
        if captured[:1].islower():
            captured = captured[:1].upper() + captured[1:]
        return captured
    return None


def same_location_label(a: Any, b: Any) -> bool:
    ka = loose_location_key(a)
    kb = loose_location_key(b)
    return bool(ka) and ka == kb


_ARRIVAL_CUE_RE = re.compile(
    r"(?ix)\b(?:"
    r"get(?:s|ting)?\s+to|got\s+to|make(?:s|it|ing)?\s+it\s+to|made\s+it\s+to|"
    r"arrive(?:s|d)?\s+(?:at|in)|pull(?:s|ed|ing)?\s+up|park(?:s|ed|ing)?\s+(?:at|in|outside|near)|"
    r"reach(?:es|ed|ing)?\s+(?:the\s+)?|show(?:s|ed|ing)?\s+up|"
    r"drive(?:s|ing)?\s+to|drove\s+to|head(?:s|ed|ing)?\s+to|walk(?:s|ed|ing)?\s+to|"
    r"finally\s+(?:get|made|reach|arrive)"
    r")\b"
)


def _label_mentioned_in_turn_text(label: str, turn_text: str) -> bool:
    raw = str(label or "").strip()
    if not raw:
        return False
    hay = str(turn_text or "").lower()
    if raw.lower() in hay:
        return True
    if raw.lower().startswith("the ") and raw[4:].lower() in hay:
        return True
    key = loose_location_key(raw)
    if not key:
        return False
    for token in re.findall(r"[a-z0-9']+", hay):
        if loose_location_key(token) == key:
            return True
    return False


def turn_supports_analyst_location(
    context: Optional[dict],
    new_label: str,
    turn_text: str,
) -> bool:
    """Broader than Tier-A alone: arrival language + mintable place label in this turn."""
    new = str(new_label or "").strip()
    if not new:
        return False
    from engine.analyst_attributes import is_location_value_sane

    if not is_location_value_sane(new):
        return False
    if isinstance(context, dict):
        scene = str(context.get("scene") or "").strip()
        if scene and same_location_label(scene, new):
            return False
    if should_skip_location_transfer(new, context):
        return False
    if not _label_is_acceptable_destination(new, context):
        return False
    blob = str(turn_text or "").strip()
    if not blob or not _ARRIVAL_CUE_RE.search(blob):
        return False
    if _label_mentioned_in_turn_text(new, blob):
        return True
    if _is_new_site_label(new):
        return True
    return _is_short_proper_noun_site(new)


def player_location_extract_is_actionable(
    context: Optional[dict],
    new_label: str,
    turn_text: str,
) -> bool:
    """True when this turn's prose supports relocating the player to ``new_label``.

    Restatements of the live scene are not actionable. A *new* place must appear as
    travel language or an everyday place noun in this turn — otherwise a discarded
    regen draft's location.current leaks into the next draft's HUD.
    """
    new = str(new_label or "").strip()
    if not new:
        return False
    scene = ""
    if isinstance(context, dict):
        scene = str(context.get("scene") or "").strip()
    if scene and same_location_label(scene, new):
        return False
    established = turn_establishes_place(str(turn_text or ""), context)
    if established and same_location_label(established, new):
        return True
    return turn_supports_analyst_location(context, new, str(turn_text or ""))


_MEAL_SITE_HINTS = ("diner", "cafe", "café", "restaurant", "burger", "joint")
_BAR_SITE_HINTS = ("bar", "pub")


def _label_has_hint(label: str, hints: tuple[str, ...]) -> bool:
    low = str(label or "").lower()
    if not low.strip():
        return False
    return any(re.search(rf"\b{re.escape(hint)}\b", low) for hint in hints)


def _same_kind_of_venue(label: str, scene: str) -> bool:
    """Diner/cafe/burger-joint restatements are one meal site; a bar is not."""
    if _label_has_hint(label, _MEAL_SITE_HINTS) and _label_has_hint(scene, _MEAL_SITE_HINTS):
        return True
    if _label_has_hint(label, _BAR_SITE_HINTS) and _label_has_hint(scene, _BAR_SITE_HINTS):
        return True
    return False


def _mention_is_current_venue(
    label: str,
    scene: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    """True when ``label`` is the live site, a room inside it, or the same kind of venue."""
    if not str(label or "").strip() or not str(scene or "").strip():
        return False
    if same_location_label(label, scene):
        return True
    if same_site(label, scene, index):
        return True
    if _is_interior_room(label):
        return True
    return _same_kind_of_venue(label, scene)


def turn_establishes_place(
    text: str,
    context: Optional[dict] = None,
) -> Optional[str]:
    """Explicit travel language only (no bare place-noun scan).

    Bare nouns like ``bar`` in dialogue were moved out — analyst owns scene deltas;
    Tier-A player travel still uses ``extract_explicit_location_label`` here.
    """
    ctx = context if isinstance(context, dict) else None

    label = extract_explicit_location_label(text, ctx)
    if label:
        if should_skip_location_transfer(label, ctx):
            return None
        return label
    return None


def commit_scene_move(context: Optional[dict], label: str) -> Optional[Dict[str, Any]]:
    """Single scene writer for travel language and ``/location``.

    Registers a session node, sets ``context['scene']``, and stamps the
    session player's ``location.current`` only. Returns move info or None
    when the scene already matches. Does not interpret travel verbs.
    Occupancy (drop/inject) is always ``after_scene_commit`` from callers —
    not from this function.
    """
    if not isinstance(context, dict):
        return None
    label = str(label or "").strip()
    if not label:
        return None
    node = register_session_location(context, label)
    if not node:
        return None
    label = str(node.get("name") or label).strip() or label
    previous = str(context.get("scene") or "").strip()
    if previous and loose_location_key(previous) == loose_location_key(label):
        return None
    context["scene"] = label
    try:
        from engine.presence.travel import stamp_player_on_scene_commit

        stamp_player_on_scene_commit(context, label)
    except Exception:
        pass
    try:
        context["_explicit_location_move_turn"] = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        pass
    return {"label": label, "previous": previous}


def apply_explicit_location_move(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
) -> Optional[Dict[str, Any]]:
    """Move live ``scene`` when travel language names a new site *or habitable room*.

    Bathrooms, doors, booths, and waypoints of the current place are not
    transfers. Kitchen/bedroom/office update the HUD; occupancy still uses the
    parent site so apartment siblings do not despawn.
    Occupancy runs after this so a new diner is a new site, not ``same_site``.
    ``/location`` still calls ``commit_scene_move`` directly.
    """
    if not isinstance(context, dict):
        return None
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return None
    label = extract_explicit_location_label(
        f"{user_input or ''}\n{narration or ''}",
        context,
    )
    if not label or should_skip_location_transfer(label, context):
        return None
    return commit_scene_move(context, label)


def apply_tier_a_location_move(
    context: Optional[dict],
    *,
    user_input: str = "",
    run_encounter: bool = True,
) -> Optional[Dict[str, Any]]:
    """Player-input-only travel regex (no narration). Optionally runs occupancy finalize."""
    info = apply_explicit_location_move(
        context,
        user_input=user_input,
        narration="",
    )
    if not info or not isinstance(context, dict):
        return info
    context["_scene_commit_source"] = "regex_tier_a"
    if run_encounter:
        from engine.presence import after_scene_commit

        fin = after_scene_commit(
            context,
            previous=str(info.get("previous") or ""),
            source="regex_tier_a",
        )
        info = dict(info)
        info["finalize"] = fin
    return info


_OUTDOOR_SETTING_CUE_RE = re.compile(
    r"(?ix)"
    r"\b("
    r"street|sidewalk|curb|stoop|walk-up|walkup|driveway|parking\s+lot|"
    r"outdoors|outside|open\s+air|cold\s+air|gray\s+air|grey\s+air|"
    r"car\s+heater|start(?:s|ed|ing)?\s+the\s+engine|in\s+the\s+car|"
    r"February\s+in\s+Toronto"
    r")\b"
)


def infer_scene_label_from_story_prose(
    *,
    user_input: str = "",
    narration: str = "",
    context: Optional[dict] = None,
) -> Optional[str]:
    """Outdoor exit cue only — no narration place-noun or travel inference.

    Scene changes from prose go through analyst extract; this net only handles
    the narrow indoor→street case when outdoor cues appear in narration.
    """
    ctx = context if isinstance(context, dict) else {}
    narr = str(narration or "").strip()
    if not narr:
        return None
    scene = str(ctx.get("scene") or "").strip()
    if not scene or not _OUTDOOR_SETTING_CUE_RE.search(narr):
        return None
    scene_key = loose_location_key(scene)
    indoor_site = any(
        hint in scene_key
        for hint in (
            "diner", "apartment", "kitchen", "bedroom", "livingroom",
            "house", "cafe", "restaurant", "office", "inside",
        )
    ) or _is_habitable_room(scene)
    if not indoor_site:
        return None
    for candidate in ("Street", "Outside", "Sidewalk"):
        node = register_session_location(ctx, candidate)
        if node:
            return str(node.get("name") or candidate).strip() or candidate
    return None


def extractions_committed_location(extractions: Any) -> bool:
    if not isinstance(extractions, list):
        return False
    for ext in extractions:
        if not isinstance(ext, dict) or not ext.get("committed"):
            continue
        if str(ext.get("type") or "").strip().lower() != "attribute":
            continue
        if str(ext.get("attribute") or "").strip() == "location.current":
            return True
    return False


def try_narrator_scene_safety_net(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    analyst_committed_location: bool = False,
) -> Optional[Dict[str, Any]]:
    """Commit scene from prose inference when analyst did not (locks respected)."""
    if analyst_committed_location or not isinstance(context, dict):
        return None
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return {"skipped": True, "reason": "location_locked", "source": "safety_net"}
    previous = str(context.get("scene") or "").strip()
    label = infer_scene_label_from_story_prose(
        user_input=user_input,
        narration=narration,
        context=context,
    )
    if not label:
        return None
    info = commit_scene_move(context, label)
    if not info:
        return None
    context["_scene_commit_source"] = "safety_net"
    from engine.presence import after_scene_commit

    fin = after_scene_commit(
        context,
        previous=str(info.get("previous") or previous),
        source="safety_net",
    )
    return {
        "source": "safety_net",
        "previous": previous,
        "label": info.get("label") or label,
        "finalize": fin,
        **info,
    }
