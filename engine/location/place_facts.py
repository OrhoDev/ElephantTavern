"""What the author wrote about the place a scene is in, for the narrator's ``<now>``.

``locations.json`` rows carry a description and may add who holds the place, its house
rules, what changes after dark, and the ways out. A room takes the last ones it lacks from
the place around it. These are facts about a place and never move the scene.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_TEXT_KEYS = ("held_by", "house_rules", "after_dark")
_DARK_BANDS = frozenset({"evening", "night", "late_night"})
_DESCRIPTION_CHARS = 420
_AROUND_CHARS = 180
_DETAIL_CHARS = 240
_MAX_LISTED = 8


def _clean(raw: Any) -> str:
    return " ".join(str(raw or "").split())


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _sentence(text: str) -> str:
    return text if not text or text[-1] in ".!?…" else f"{text}."


def normalize_ways_out(raw: Any) -> List[Dict[str, str]]:
    """Rows of ``{to, how}``. A plain string may say both: ``Ember Market: ten minutes down``."""
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            to, how = _clean(item.get("to") or item.get("name")), _clean(item.get("how"))
        else:
            to, _, how = (part.strip() for part in _clean(item).partition(":"))
        if not to or to.casefold() in seen:
            continue
        seen.add(to.casefold())
        out.append({"to": to, "how": how} if how else {"to": to})
    return out


def normalize_place_details(raw: Dict[str, Any]) -> Dict[str, Any]:
    """The optional keys, only the ones the author filled in."""
    out: Dict[str, Any] = {}
    for key in _TEXT_KEYS:
        text = str(raw.get(key) or "").strip()
        if text:
            out[key] = text
    ways = normalize_ways_out(raw.get("leads_to"))
    if ways:
        out["leads_to"] = ways
    return out


def _rows(context: dict) -> List[Dict[str, Any]]:
    rows = getattr(context.get("state_manager"), "locations", None)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _find(rows: List[Dict[str, Any]], label: Any) -> Optional[Dict[str, Any]]:
    from engine.location.tree import build_location_index, loose_location_key, resolve_location_node

    node = resolve_location_node(str(label or ""), build_location_index(rows))
    if not node:
        return None
    key = loose_location_key(node["id"]) or loose_location_key(node["name"])
    return next((r for r in rows if key in (loose_location_key(r.get("id")), loose_location_key(r.get("name")))), None)


def _around(rows: List[Dict[str, Any]], row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The places this one is inside, nearest first."""
    chain: List[Dict[str, Any]] = []
    current = row
    while current.get("parent"):
        parent = _find(rows, current["parent"])
        if parent is None or parent is row or parent in chain:
            break
        chain.append(parent)
        current = parent
    return chain


def _is_dark(context: dict) -> Optional[bool]:
    """None when this chat has no clock."""
    from engine.chrono.bands import CHRONO_BANDS, band_index_for_minutes

    clock = context.get("chrono")
    if not isinstance(clock, dict) or clock.get("minutes") is None:
        return None
    try:
        return CHRONO_BANDS[band_index_for_minutes(int(clock["minutes"]))].id in _DARK_BANDS
    except (TypeError, ValueError):
        return None


def _ways_out(rows: List[Dict[str, Any]], chain: List[Dict[str, Any]]) -> List[str]:
    """Written on either end: a road the other place lists leads back here too."""
    here = {str(place.get("name")) for place in chain}
    ways: Dict[str, str] = {}
    for place in chain:
        for way in place.get("leads_to") or []:
            target = _find(rows, way["to"])
            name = str(target["name"]) if target else way["to"]
            if name not in here:
                ways.setdefault(name, way.get("how", ""))
    for other in rows:
        if str(other.get("name")) in here:
            continue
        for way in other.get("leads_to") or []:
            target = _find(rows, way["to"])
            if target and str(target.get("name")) in here:
                ways.setdefault(str(other["name"]), way.get("how", ""))
    return [f"{name} ({how})" if how else name for name, how in ways.items()][:_MAX_LISTED]


def place_details_sentence(row: Dict[str, Any]) -> str:
    """The short form, for a place that is only mentioned."""
    parts = []
    if row.get("held_by"):
        parts.append(f"Held by {_clean(row['held_by'])}.")
    if row.get("house_rules"):
        parts.append(_sentence(f"House rules: {_clip(_clean(row['house_rules']), 120)}"))
    return " ".join(parts)


def current_place_text(context: Optional[dict]) -> str:
    """Empty when the author wrote nothing about where this scene is."""
    from engine.secrets import redact_secret_bodies

    if not isinstance(context, dict):
        return ""
    rows = _rows(context)
    scene = context.get("scene")
    if isinstance(scene, dict):
        scene = scene.get("name") or scene.get("label") or scene.get("id")
    row = _find(rows, scene) if rows and scene else None
    if row is None:
        return ""
    chain = [row, *_around(rows, row)]
    name = str(row["name"])
    lines: List[str] = []

    def _nearest(key: str) -> str:
        return next((_clean(place[key]) for place in chain if place.get(key)), "")

    description = _clip(_clean(row.get("description")), _DESCRIPTION_CHARS)
    if description:
        lines.append(_sentence(f"{name}: {description}"))
    if len(chain) > 1:
        outer = chain[1]
        around = _clip(_clean(outer.get("description")), _AROUND_CHARS)
        lines.append(_sentence(f"It is inside {outer['name']}{f': {around}' if around else ''}"))
    if _nearest("held_by"):
        lines.append(f"Held by {_nearest('held_by')}.")
    if _nearest("house_rules"):
        lines.append(_sentence(f"House rules: {_clip(_nearest('house_rules'), _DETAIL_CHARS)}"))
    dark = _is_dark(context)
    if _nearest("after_dark") and dark is not False:
        lines.append(_sentence(f"{'It is dark now' if dark else 'After dark'}: {_clip(_nearest('after_dark'), _DETAIL_CHARS)}"))
    inside = [str(r["name"]) for r in rows if r.get("parent") and _find(rows, r["parent"]) is row][:_MAX_LISTED]
    if inside:
        lines.append(f"Inside it: {', '.join(inside)}.")
    ways = _ways_out(rows, chain)
    if ways:
        lines.append(f"Ways out: {', '.join(ways)}.")
    if not lines:
        return ""
    lines.insert(0, "About this place, as a rule. Anything the story has changed since then wins:")
    return "\n".join(filter(None, (redact_secret_bodies(line, context) for line in lines)))
