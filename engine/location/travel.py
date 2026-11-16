"""Spatial context: session snapshots, site tree, travel extraction, scene commits."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.location.session import (
    _GENERIC_PLACE_LABELS,
    _THRESHOLD_KEYS,
    _destination_from_transit_label,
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
    r"|walk(?:s|ed|ing)?\s+(?:back\s+|out\s+)?(?:in(?:to)?|to|toward|towards)"
    # Locomotion "head toward X" — not body-part "tilt my head toward her".
    # Stacked fixed-width lookbehinds (Python re forbids variable-width).
    r"|(?<!my )(?<!his )(?<!her )(?<!your )(?<!their )(?<!our )(?<!the )"
    r"head(?:s|ed|ing)?\s+(?:back\s+)?"
    r"(?:into|to|for|toward|towards|out(?:\s+to)?)"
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
    r"|direct(?:s|ed|ing)?\s+(?:myself|yourself|ourselves)?\s+to"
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
_LEADING_ARTICLE_RE = re.compile(r"(?i)^(?:the|a|an)\s+")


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
        index = location_index_from_context(context)
        node = resolve_location_node(captured, index) if index else None
        if not node and captured.lower().startswith("the "):
            node = resolve_location_node(captured[4:], index) if index else None
        if node:
            return str(node.get("name") or node.get("id") or captured).strip() or captured
        captured = _trim_to_place_head(captured)
        if not captured:
            continue
        # "step into the lane and start walking toward Ember Market" — first verb
        # captures the lane clause; peel a nested travel phrase inside the capture.
        if re.search(
            r"(?ix)\b(?:and\s+)?(?:start\s+)?"
            r"(?:walk(?:s|ed|ing)?|head(?:s|ed|ing)?|go(?:es|ing)?|"
            r"run(?:s|ning)?|trek(?:s|ed|ing)?|make(?:s|ing)?)\b",
            captured,
        ):
            nested = extract_explicit_location_label(captured, context)
            if nested and not same_location_label(nested, captured):
                captured = _trim_to_place_head(nested) or nested
                if not captured or not is_location_value_sane(captured):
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
    soft = ""
    if isinstance(context, dict):
        scene = str(context.get("scene") or "").strip()
        soft = str(context.get("_soft_travel_label") or "").strip()
    if scene and same_location_label(scene, new):
        # Soft Tier-A may already have moved the HUD; still allow durable stamp.
        if soft and same_location_label(soft, new):
            return True
        return False
    established = turn_establishes_place(str(turn_text or ""), context)
    if established and same_location_label(established, new):
        return True
    return turn_supports_analyst_location(context, new, str(turn_text or ""))


def analyst_location_corroborated(
    context: Optional[dict],
    entity_name: str,
    new_label: str,
    turn_text: str,
    *,
    is_player: bool,
) -> bool:
    """A new place commits when this turn established it in travel language.

    Player line, narration (including narrator scene shifts), or a soft travel
    label already set this turn all count. Same-scene restatements stay
    ungrounded for the player. NPCs may stamp onto the live scene when that
    scene was committed this turn (soft travel / narrator / travel / analyst).
    """
    _ = entity_name
    new = str(new_label or "").strip()
    if not new:
        return False
    if location_is_fixture_or_threshold(new):
        return False
    scene = ""
    soft = ""
    user = ""
    narr = ""
    commit_src = ""
    ctx = context if isinstance(context, dict) else None
    if ctx is not None:
        scene = str(ctx.get("scene") or "").strip()
        soft = str(ctx.get("_soft_travel_label") or "").strip()
        user = str(ctx.get("_turn_user_input") or "")
        narr = str(ctx.get("_turn_narration") or "")
        commit_src = str(ctx.get("_scene_commit_source") or "").strip().lower()
    if soft and same_location_label(soft, new):
        return True
    # NPC durable stamp onto a same-turn scene commit (cast follow / arrival).
    if (
        not is_player
        and scene
        and same_location_label(scene, new)
        and (
            soft
            or commit_src
            in {
                "narrator_scene_update",
                "soft_travel",
                "travel",
                "analyst",
                "explicit",
            }
        )
    ):
        return True
    if scene and same_location_label(scene, new):
        return False
    for blob in (user, narr, turn_text):
        established = turn_establishes_place(blob, ctx)
        if established and same_location_label(established, new):
            return True
    return False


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


def bare_site_kind(label: str) -> str:
    """A label that is only a venue kind (``cafe``, ``the road``), not a proper name."""
    from engine.location.session import _SITE_HINTS

    raw = _LEADING_ARTICLE_RE.sub("", str(label or "").strip().lower())
    raw = raw.replace("é", "e")
    if not raw or " " in raw:
        return ""
    hints = {hint.replace("é", "e") for hint in _SITE_HINTS}
    return raw if raw in hints else ""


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


def commit_scene_move(
    context: Optional[dict],
    label: str,
    *,
    stamp_player: bool = True,
    mark_explicit_turn: bool = True,
) -> Optional[Dict[str, Any]]:
    """Single scene writer for travel language and ``/location``.

    Registers a session node and sets ``context['scene']``. By default also stamps
    the session player's ``location.current`` and marks
    ``_explicit_location_move_turn``. Soft HUD/encounter commits may omit those so
    the analyst still owns durable ``location.current``. Returns move info or None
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
    if stamp_player:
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
    if mark_explicit_turn:
        try:
            context["_explicit_location_move_turn"] = int(context.get("turn_count") or 0)
        except (TypeError, ValueError):
            pass
    return {"label": label, "previous": previous}


def cue_player_site_relocation(
    context: Optional[dict],
    *,
    user_input: str = "",
) -> Optional[Dict[str, Any]]:
    """Extract player travel and cue SITE MOVE without committing ``scene``.

    Narrator ``<scene_update>`` (or ``/location`` / god) is the place authority.
    Catalog / venue-hint extracts become a named soft cue; metaphor / short-proper
    extracts only set a vague relocation cue so assemble does not force junk tags.
    """
    if not isinstance(context, dict):
        return None
    from engine.location.session import is_named_site_cue
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return None
    context.pop("_vague_site_move_cued", None)
    proposed = extract_explicit_location_label(str(user_input or ""), context)
    if not proposed:
        return None
    reused = reuse_generic_site(proposed, context)
    if reused:
        if same_location_label(reused, context.get("scene")):
            return None
        label = reused
    elif should_skip_location_transfer(proposed, context):
        return None
    else:
        label = proposed
    previous = str(context.get("scene") or "").strip()
    context["_pending_site_cue"] = label
    named = is_named_site_cue(label, context)
    if named:
        context["_soft_travel_label"] = label
    else:
        # Do not poison SITE MOVE with metaphor labels.
        context.pop("_soft_travel_label", None)
        context["_vague_site_move_cued"] = True
    info: Dict[str, Any] = {
        "label": label,
        "previous": previous,
        "cued": True,
        "commit": False,
        "named_cue": bool(named),
    }
    if reused:
        info["reused"] = True
        info["proposed"] = proposed
    return info


def apply_explicit_location_move(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    durable: bool = True,
) -> Optional[Dict[str, Any]]:
    """Move live ``scene`` when **player-input** travel language names a new site.

    Only ``user_input`` is scanned for travel verbs. Narration is ignored here so
    NPC/crowd movement in narrator prose does not relocate the session player.
    Bathrooms, doors, booths, and waypoints of the current place are not
    transfers. Kitchen/bedroom/office update the HUD; occupancy still uses the
    parent site so apartment siblings do not despawn.
    Occupancy runs after this so a new diner is a new site, not ``same_site``.
    ``/location`` still calls ``commit_scene_move`` directly.

    Pre-narration turn staging uses ``cue_player_site_relocation`` instead so
    place authority stays with narrator ``<scene_update>``.

    When ``durable`` is False, only the HUD scene moves (for occupancy/encounters);
    player ``location.current`` and ``_explicit_location_move_turn`` are left for
    the analyst / post-analyst fallback.
    """
    if not isinstance(context, dict):
        return None
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return None
    proposed = extract_explicit_location_label(str(user_input or ""), context)
    if not proposed:
        return None
    reused = reuse_generic_site(proposed, context)
    if reused:
        if same_location_label(reused, context.get("scene")):
            return None
        label = reused
    elif should_skip_location_transfer(proposed, context):
        return None
    else:
        label = proposed
    info = commit_scene_move(
        context,
        label,
        stamp_player=bool(durable),
        mark_explicit_turn=bool(durable),
    )
    if info and not durable:
        context["_soft_travel_label"] = str(info.get("label") or label).strip()
        info = dict(info)
        info["durable"] = False
    if info and reused:
        info = dict(info)
        info["reused"] = True
        info["proposed"] = proposed
    return info


def finalize_soft_travel_as_durable(context: Optional[dict]) -> Optional[Dict[str, Any]]:
    """Stamp player location after a soft HUD travel when the analyst did not."""
    if not isinstance(context, dict):
        return None
    label = str(context.get("_soft_travel_label") or "").strip()
    if not label:
        return None
    from engine.location.resolve import scene_committed_this_turn

    if scene_committed_this_turn(context):
        context.pop("_soft_travel_label", None)
        return None
    scene = str(context.get("scene") or "").strip()
    if scene and loose_location_key(scene) != loose_location_key(label):
        # Soft label no longer matches live scene; drop the pending stamp.
        context.pop("_soft_travel_label", None)
        return None
    try:
        from engine.presence.travel import stamp_player_on_scene_commit

        stamp_player_on_scene_commit(context, label)
    except Exception:
        pass
    try:
        context["_explicit_location_move_turn"] = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        pass
    context.pop("_soft_travel_label", None)
    return {"label": label, "previous": scene or "", "source": "soft_travel_finalize"}


def infer_scene_label_from_story_prose(
    *,
    user_input: str = "",
    narration: str = "",
    context: Optional[dict] = None,
) -> Optional[str]:
    """Retired. Weather and street nouns are not a location."""
    del user_input, narration, context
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
