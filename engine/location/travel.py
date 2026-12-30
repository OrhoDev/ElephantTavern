"""Spatial context: session snapshots, site tree, scene commits."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.location.session import (
    _is_interior_room,
    _is_transit_landmark,
    location_is_fixture_or_threshold,
    register_session_location,
)
from engine.location.tree import (
    loose_location_key,
    same_site,
)
from engine.name_ids import name_words
_MEAL_SITE_HINTS = (
    "diner",
    "cafe",
    "café",
    "restaurant",
    "burger",
    "joint",
    "cup",
    "coffee",
)
_BAR_SITE_HINTS = ("bar", "pub")
_VENUE_KIND_HINTS = ("club", "venue")
_VENUE_PLACE_HINTS = (
    "club",
    "venue",
    "theatre",
    "theater",
    "palace",
    "sonic",
    "knuckles",
    "gig",
    "stage",
)
_LEADING_ARTICLE_RE = re.compile(r"(?i)^(?:the|a|an)\s+")


def _article_free_place_key(value: Any) -> str:
    text = re.sub(r"(?i)^the\s+", "", str(value or "").strip())
    return loose_location_key(text)


def same_location_label(a: Any, b: Any) -> bool:
    ka = _article_free_place_key(a)
    kb = _article_free_place_key(b)
    return bool(ka) and ka == kb


def _scene_label_committed_this_turn(context: Optional[dict], label: str) -> bool:
    """True when this turn's scene commit already stored ``label``."""
    if not isinstance(context, dict):
        return False
    new = str(label or "").strip()
    if not new:
        return False
    from engine.location.resolve import scene_committed_this_turn

    if not scene_committed_this_turn(context):
        return False
    scene = str(context.get("scene") or "").strip()
    move = context.get("_scene_move")
    stored = ""
    if isinstance(move, dict):
        stored = str(move.get("label") or "").strip()
    return same_location_label(scene, new) or same_location_label(stored, new)


def player_location_extract_is_actionable(
    context: Optional[dict],
    new_label: str,
    turn_text: str,
) -> bool:
    """True when this turn already committed ``new_label`` as the scene.

    A player line does not make a place actionable. A restatement of a scene
    that this turn did not commit stays false.
    """
    del turn_text
    new = str(new_label or "").strip()
    if not new or location_is_fixture_or_threshold(new):
        return False
    return _scene_label_committed_this_turn(context, new)


def analyst_location_corroborated(
    context: Optional[dict],
    entity_name: str,
    new_label: str,
    turn_text: str,
    *,
    is_player: bool,
) -> bool:
    """A place is grounded when this turn's scene commit already stored it.

    Travel verbs in the player line do not ground a new place. A same-scene
    restatement from a turn that did not commit the scene stays ungrounded.
    """
    del entity_name, turn_text, is_player
    new = str(new_label or "").strip()
    if not new or location_is_fixture_or_threshold(new):
        return False
    return _scene_label_committed_this_turn(context, new)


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
    # Bare "club" / "venue" should reuse the live music venue, not mint Club #2.
    if _label_has_hint(label, _VENUE_KIND_HINTS) and _label_has_hint(scene, _VENUE_PLACE_HINTS):
        return True
    return False


def bare_site_kind(label: str) -> str:
    """A label that is only a venue kind (``cafe``, ``the road``), not a proper name."""
    from engine.location.session import _SITE_HINTS

    raw = _LEADING_ARTICLE_RE.sub("", str(label or "").strip().lower())
    raw = raw.replace("é", "e")
    if not raw or " " in raw:
        return ""
    hints = {hint.replace("é", "e") for hint in _SITE_HINTS}
    return raw if raw in hints else ""


_MINOR_EXTERIOR_TOKENS = frozenset({
    "sidewalk", "curb", "kerb", "pavement", "stoop", "step", "steps",
    "outside", "outdoors", "outdoor", "alley", "street", "road",
    "lane", "path", "corner", "block",
})
# Points at the place they are already in. Not a new establishment.
_CURRENT_PLACE_POINTERS = frozenset({
    "venue", "place", "building", "premises", "site", "spot",
})
_POINTER_GLUE = frozenset({
    "the", "a", "an", "of", "behind", "out", "back", "at", "by", "near",
    "beside", "around", "front", "in", "to", "and", "its", "their",
    "this", "that", "on",
})


def _authored_catalog_names(context: Optional[dict]) -> List[str]:
    if not isinstance(context, dict):
        return []
    sm = context.get("state_manager")
    names: List[str] = []
    for loc in getattr(sm, "locations", None) or []:
        if not isinstance(loc, dict):
            continue
        name = str(loc.get("name") or "").strip()
        if len(name) >= 4:
            names.append(name)
    names.sort(key=len, reverse=True)
    return names


def _mentioned_authored_name(label: str, names: List[str]) -> str:
    """Catalog name in ``label`` as whole words. ``Hall`` is not ``hallway``."""
    text = str(label or "")
    if not text.strip():
        return ""
    for name in names:
        token = str(name or "").strip()
        if not token:
            continue
        if re.search(rf"(?i)(?<!\w){re.escape(token)}(?!\w)", text):
            return name
    return ""


def _place_tokens(label: str) -> List[str]:
    low = re.sub(r"\s+", " ", str(label or "").strip().lower()).replace("é", "e")
    return name_words(low.replace("'", ""))


def _establishment_tokens() -> set:
    from engine.location.session import _SITE_HINTS

    tokens = set()
    for hint in _SITE_HINTS:
        token = hint.replace("é", "e").lower().replace(" ", "")
        if token in _MINOR_EXTERIOR_TOKENS or token in _CURRENT_PLACE_POINTERS:
            continue
        if token in {"street", "sidewalk", "alley"}:
            continue
        tokens.add(token)
    return tokens


def _points_at_current_place(label: str) -> bool:
    """'The venue' or 'alley behind the venue' names the place they are already in."""
    tokens = [tok for tok in _place_tokens(label) if tok not in _POINTER_GLUE]
    if not tokens:
        return False
    allowed = _CURRENT_PLACE_POINTERS | _MINOR_EXTERIOR_TOKENS
    return all(tok in allowed for tok in tokens)


def is_minor_exterior_label(label: str) -> bool:
    """A curb, sidewalk, alley, or street. A named shop or diner is not."""
    low = re.sub(r"\s+", " ", str(label or "").strip().lower()).replace("é", "e")
    if not low:
        return False
    tokens = _place_tokens(label)
    if any(tok in _establishment_tokens() for tok in tokens):
        return False
    if "fire escape" in low or "fireescape" in low.replace(" ", ""):
        return True
    return any(tok in _MINOR_EXTERIOR_TOKENS for tok in tokens)


def authored_or_current_for_minor(label: str, context: Optional[dict]) -> str:
    """Prefer a catalog place. A minor exterior keeps that place instead of minting."""
    if not isinstance(context, dict):
        return ""
    mentioned = _mentioned_authored_name(label, _authored_catalog_names(context))
    if mentioned:
        return mentioned
    if not is_minor_exterior_label(label) and not _points_at_current_place(label):
        return ""
    current = str(context.get("scene") or "").strip()
    if not current or is_minor_exterior_label(current):
        for name in _authored_catalog_names(context):
            if current and name.casefold() == current.casefold():
                return name
        return current
    return current


def reuse_generic_site(label: str, context: Optional[dict]) -> str:
    """Return an existing same-kind site instead of minting a second cafe or road."""
    kind = bare_site_kind(label)
    if not kind or not isinstance(context, dict):
        return ""
    names: List[str] = []
    scene = str(context.get("scene") or "").strip()
    if scene:
        names.append(scene)
    for row in context.get("session_locations") or []:
        if isinstance(row, dict):
            name = str(row.get("name") or "").strip()
        else:
            name = str(row or "").strip()
        if name:
            names.append(name)
    sm = context.get("state_manager")
    for loc in getattr(sm, "locations", None) or []:
        if isinstance(loc, dict):
            name = str(loc.get("name") or "").strip()
            if name:
                names.append(name)
    for name in names:
        if _same_kind_of_venue(label, name) or _label_has_hint(name, (kind,)):
            return name
    return ""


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


def should_skip_location_transfer(
    label: str,
    context: Optional[dict] = None,
) -> bool:
    """True when ``label`` is the current site, a bathroom/door, or a waypoint."""
    if location_is_fixture_or_threshold(label) or _is_transit_landmark(label):
        return True
    ctx = context if isinstance(context, dict) else None
    scene = str((ctx or {}).get("scene") or "").strip()
    if not scene:
        return False
    if same_location_label(label, scene):
        return True
    if _same_kind_of_venue(label, scene):
        return True
    reused = reuse_generic_site(label, ctx)
    return bool(reused and same_location_label(reused, scene))


def publish_scene_move(
    context: Optional[dict],
    info: Dict[str, Any],
    *,
    diagnostics: Optional[dict] = None,
) -> Dict[str, Any]:
    """Canonical place-change receipt for this turn.

    Written only for real commits (and stamp-only soft finalize). Never for cues.
    Stores on ``context['_scene_move']`` and mirrors into ``diagnostics['scene_move']``
    when a diagnostics dict is provided. Also mirrors a slim
    ``explicit_location_move`` alias for older clients.
    """
    payload = {
        "label": str(info.get("label") or "").strip(),
        "previous": str(info.get("previous") or "").strip(),
        "source": str(info.get("source") or "").strip(),
    }
    if info.get("stamp_only"):
        payload["stamp_only"] = True
    if info.get("reused"):
        payload["reused"] = True
    if info.get("proposed"):
        payload["proposed"] = info.get("proposed")
    fin = info.get("finalize")
    if isinstance(fin, dict):
        payload["finalize"] = fin
    if isinstance(context, dict) and payload["label"]:
        context["_scene_move"] = payload
    if isinstance(diagnostics, dict) and payload["label"]:
        diagnostics["scene_move"] = payload
        # Compat alias: same committed place, no cue-only noise.
        diagnostics["explicit_location_move"] = {
            "label": payload["label"],
            "previous": payload["previous"],
            "source": payload["source"],
        }
        if payload.get("stamp_only"):
            diagnostics["explicit_location_move"]["stamp_only"] = True
    return payload


def clear_scene_move_receipt(context: Optional[dict]) -> None:
    """Drop the previous beat's place receipt.

    A later turn republishes a move only when this beat commits one.
    """
    if isinstance(context, dict):
        context.pop("_scene_move", None)


def attach_scene_move_diagnostics(
    context: Optional[dict],
    diagnostics: Optional[dict],
) -> Optional[Dict[str, Any]]:
    """Copy ``context['_scene_move']`` onto turn diagnostics if present."""
    if not isinstance(context, dict) or not isinstance(diagnostics, dict):
        return None
    move = context.get("_scene_move")
    if not isinstance(move, dict) or not str(move.get("label") or "").strip():
        return None
    return publish_scene_move(context, move, diagnostics=diagnostics)


def commit_scene_move(
    context: Optional[dict],
    label: str,
    *,
    stamp_player: bool = True,
    mark_explicit_turn: bool = True,
    source: str = "",
    diagnostics: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    """Single scene writer for a narrator tag, ``/location``, and god mode.

    Registers a session node and sets ``context['scene']``. By default also stamps
    the session player's ``location.current`` and marks
    ``_explicit_location_move_turn``. Soft HUD/encounter commits may omit those so
    the analyst still owns durable ``location.current``. Returns move info or None
    when the scene already matches, or when that player stamp cannot be written.
    A failed stamp leaves the scene label on the previous place and does not
    publish ``scene_move``. Does not interpret travel verbs.
    Occupancy (drop/inject) is always ``after_scene_commit`` from callers —
    not from this function.

    On a real commit, publishes ``scene_move`` (see ``publish_scene_move``).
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
    # Publish the destination only after the player stamp sticks. A failed
    # write restores the previous inline location and raises; catching that
    # without rolling the label back would leave the scene on the new place
    # while both stamp copies stay on the old one.
    if stamp_player:
        try:
            from engine.presence.travel import stamp_player_on_scene_commit

            stamp_player_on_scene_commit(context, label)
        except Exception:
            return None
    context["scene"] = label
    # Any real scene writer drops stale SITE MOVE hammers (slash / god / soft
    # commit / narrator) so the next beat cannot force a prior soft cue.
    context.pop("_soft_travel_label", None)
    context.pop("_pending_site_cue", None)
    context.pop("_vague_site_move_cued", None)
    context.pop("_exterior_leave_cued", None)
    try:
        from engine.context.session_persist import seed_session_roster_locations

        seed_session_roster_locations(context, keep_recorded=True)
    except Exception:
        pass
    if mark_explicit_turn:
        try:
            context["_explicit_location_move_turn"] = int(context.get("turn_count") or 0)
        except (TypeError, ValueError):
            pass
    info: Dict[str, Any] = {"label": label, "previous": previous}
    src = str(source or "").strip()
    if src:
        info["source"] = src
    publish_scene_move(context, info, diagnostics=diagnostics)
    return info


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
