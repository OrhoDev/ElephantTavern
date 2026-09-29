"""Spatial context: session snapshots, site tree, travel extraction, scene commits."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.location.session import (
    _GENERIC_PLACE_LABELS,
    _THRESHOLD_KEYS,
    _destination_from_transit_label,
    _is_habitable_room,
    _is_interior_room,
    _is_new_site_label,
    _is_transit_landmark,
    _label_is_acceptable_destination,
    _normalize_travel_label,
    _trim_to_place_head,
    location_is_fixture_or_threshold,
    register_session_location,
)
from engine.location.tree import (
    location_index_from_context,
    loose_location_key,
    resolve_location_node,
    same_site,
)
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
_MEAL_SITE_HINTS = ("diner", "cafe", "café", "restaurant", "burger", "joint")
_BAR_SITE_HINTS = ("bar", "pub")


def extract_explicit_location_label(
    text: str,
    context: Optional[dict] = None,
) -> Optional[str]:
    """Player/narration travel language → a place label, or None."""
    from engine.analyst.attributes import is_location_value_sane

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
    from engine.analyst.attributes import is_location_value_sane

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
        from engine.context.session_persist import seed_session_roster_locations

        seed_session_roster_locations(context)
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
    from engine.presence.boundary import apply_scene_side_effects

    fin = apply_scene_side_effects(context, source="safety_net", move_info=info)
    return {
        "source": "safety_net",
        "previous": previous,
        "label": info.get("label") or label,
        "finalize": fin,
        **info,
    }
