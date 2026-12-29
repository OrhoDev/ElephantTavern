"""Spatial context: session snapshots, site tree, travel extraction, scene commits."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional

def place_words(value: Any) -> List[str]:
    """Lowercase words of a place name, in any alphabet. Accents and vowel signs stay."""
    text = unicodedata.normalize("NFC", str(value or "").lower())
    return "".join(ch if ch.isalnum() or unicodedata.category(ch)[0] == "M" else " " for ch in text).split()


def loose_location_key(value: Any) -> str:
    return "".join(place_words(value))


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


def _catalog_key_ends_on_token(label: str, catalog_key: str) -> bool:
    """True when ``catalog_key`` is the label or a leading run of whole tokens.

    ``Ember Market - back stall`` starts with ``embermarket`` on a token edge.
    ``marketstall`` does not: the longer glued token is not the catalog place.
    """
    if not catalog_key:
        return False
    acc = ""
    for tok in place_words(label):
        acc += tok
        if acc == catalog_key:
            return True
        if len(acc) > len(catalog_key) or not catalog_key.startswith(acc):
            return False
    return False


def resolve_location_node(
    label: str,
    index: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    key = loose_location_key(label)
    if not key:
        return None
    hit = index.get(key)
    if hit:
        return hit
    # Compound labels like "Ember Market - back stall" → catalog Ember Market.
    # A longer glued token does not inherit a shorter catalog key.
    best: Optional[Dict[str, Any]] = None
    best_len = 0
    seen: set[int] = set()
    for node in index.values():
        marker = id(node)
        if marker in seen:
            continue
        seen.add(marker)
        for raw in (node.get("name"), node.get("id")):
            nk = loose_location_key(raw)
            if not nk or len(nk) < 4 or len(nk) <= best_len:
                continue
            if _catalog_key_ends_on_token(label, nk):
                best = node
                best_len = len(nk)
    return best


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


def _authored_place_names(index: Dict[str, Dict[str, Any]]) -> List[str]:
    names: List[str] = []
    seen: set[str] = set()
    for node in index.values():
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    names.sort(key=len, reverse=True)
    return names


def authored_places_named_in_text(
    text: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[str]:
    """Authored place names that appear in ``text``, longest first."""
    line = str(text or "")
    if not line.strip():
        return []
    found: List[str] = []
    for name in _authored_place_names(index or {}):
        if re.search(rf"(?i)\b{re.escape(name)}\b", line):
            found.append(name)
    return found


def authored_place_named_against(
    text: str,
    held: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    """An authored place in ``text`` that is not the place still open."""
    idx = index or {}
    for name in authored_places_named_in_text(text, idx):
        if held and same_site(name, held, idx):
            continue
        return name
    return ""


def text_names_site(
    text: str,
    site: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    """True when ``text`` names ``site`` or a room inside it."""
    if not str(site or "").strip():
        return False
    idx = index or {}
    for name in authored_places_named_in_text(text, idx):
        if same_site(name, site, idx):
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
