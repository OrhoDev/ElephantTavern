"""Spatial context: session snapshots, site tree, travel extraction, scene commits."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.location.tree import (
    build_location_index,
    location_index_from_context,
    loose_location_key,
    resolve_location_node,
)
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
    "lane", "path", "alley",
})
_TRANSIT_PHRASES = (
    "on the way", "on their way", "on our way", "on his way", "on her way",
    "en route", "way back", "heading back", "along the way",
)
_DEST_AFTER_TRANSIT_RE = re.compile(
    r"(?ix)\b(?:on\s+the\s+way\s+(?:back\s+)?to|back\s+to|en\s+route\s+to)\s+"
    r"(?:the\s+|a\s+|an\s+)?(.+)$"
)
_GENERIC_PLACE_LABELS = frozenset({
    "here", "there", "it", "this", "that", "place", "room", "area", "scene",
    "position", "spot", "way", "inside", "outside", "sleep", "hell", "work",
    "bed", "war", "pieces",
})
_PRONOUN_SITE_TOKENS = frozenset({
    "i", "me", "my", "mine", "you", "your", "yours",
    "he", "him", "his", "she", "her", "hers",
    "we", "us", "our", "ours", "they", "them", "their", "theirs",
})
_ABSTRACT_SITE_NOUNS = frozenset({
    "moment", "silence", "pause", "sound", "efficiency", "beat",
    "time", "breath", "look", "glance", "air", "presence",
    "rebellion", "disbelief", "love", "anger", "frustration", "protest",
    "agreement", "confusion", "panic", "despair", "delight", "horror",
    "awe", "wonder", "shock", "surprise", "tears", "laughter", "earnest",
    "earnestness", "character", "secret", "secrets", "trouble", "pain",
    "sorrow", "grief", "joy", "rage", "fury", "defiance", "denial",
    "little", "bit", "lot", "while", "enough",
    # Metaphor / situation NPs — not places ("Mira's mess together").
    "mess", "together", "deal", "situation", "threat", "joke", "song",
    "thing", "stuff", "night", "hostage", "setlist", "problem", "chaos",
    "drama", "story", "life", "past", "future", "truth", "lie", "lies",
})
_DEST_PREPOSITIONS = frozenset({"of", "to", "for", "with", "from"})
# Order and position leftovers from "walk in first" / "head in back".
_ORDER_POSITION_WORDS = frozenset({
    "first", "second", "third", "last", "next",
    "ahead", "behind", "front", "back",
})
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
    s = re.split(
        r"\b(?:because|so that|and then|while|without|before|after|then)\b",
        s,
        maxsplit=1,
    )[0].strip()
    head, sep, tail = s.partition(" and ")
    if sep and not re.search(
        r"(?i)\b(?:walk|head|go|run|trek|make|start|sprint|flee)\b",
        tail,
    ) and not re.match(r"[A-Z]", tail):
        s = head.strip()
    return s.strip(" .,-")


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


def _token_head_key(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(word or "").lower())


def _trim_to_place_head(label: str) -> str:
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
    raw = str(label or "").strip()
    tokens = [_token_head_key(t) for t in raw.split() if _token_head_key(t)]
    if not 1 <= len(tokens) <= 3:
        return False
    if any(t in _DEST_PREPOSITIONS for t in tokens):
        return False
    if any(
        t in _ABSTRACT_SITE_NOUNS
        or t in _GENERIC_PLACE_LABELS
        or t in _ORDER_POSITION_WORDS
        or t in _PRONOUN_SITE_TOKENS
        for t in tokens
    ):
        return False
    # A lone lowercase word is grammar, not a minted place. Site hints and
    # authored nodes are accepted before this check.
    if len(tokens) == 1 and raw[:1].islower():
        return False
    return True


def _is_new_site_label(label: str) -> bool:
    low = str(label or "").lower()
    for hint in _SITE_HINTS:
        if re.search(rf"\b{re.escape(hint)}\b", low):
            return True
    return False


def _label_is_acceptable_destination(
    label: str,
    context: Optional[dict] = None,
) -> bool:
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


def is_named_site_cue(label: str, context: Optional[dict] = None) -> bool:
    """True when a travel extract is safe to name in SITE MOVE (catalog / venue hint).

    Short proper nouns alone are not named cues — narrator picks Exact site name.
    """
    raw = str(label or "").strip()
    if not raw:
        return False
    index = location_index_from_context(context)
    node = resolve_location_node(raw, index) if index else None
    if not node and raw.lower().startswith("the "):
        node = resolve_location_node(raw[4:], index) if index else None
    if node:
        return True
    if _is_new_site_label(raw):
        return True
    if _is_interior_room(raw) and _is_habitable_room(raw):
        return True
    return False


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
    from engine.analyst.attributes import is_location_value_sane

    if not isinstance(context, dict):
        return None
    name = _normalize_travel_label(label)
    if not name or not is_location_value_sane(name):
        return None
    from engine.location.travel import authored_or_current_for_minor

    folded = authored_or_current_for_minor(name, context)
    if folded:
        name = folded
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

