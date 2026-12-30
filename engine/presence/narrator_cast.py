"""Spawn roster characters the narrator named as present.

The narrator proposes names. Python resolves them against the world roster
and applies ``spawn_entity``. Unknown roles are dropped. People the tag
omits stay where they are.

When a place commits and the player line already named a roster person,
Python attaches them the same way even if the narrator forgot ``<present>``.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from engine.presence.arrival import _allow_spawn
from engine.presence.roster import is_entity_in_active_scene, resolve_world_entity_key


def _mention_is_negated(token: str, blob: str) -> bool:
    """True for leave-behind / without / no / not-about framing of a name."""
    esc = re.escape(token)
    return bool(
        re.search(
            rf"(?ix)\b(?:"
            rf"not(?:\s+\w+){{0,3}}\s+{esc}"
            rf"|without\s+{esc}"
            rf"|no\s+{esc}"
            rf"|(?:leave|leaving|left)(?:\s+behind)?\s+{esc}"
            rf"|{esc}\s+stays?"
            rf"|{esc}(?:\s+and\s+\w+){{0,3}}\s+stay(?:s|ed)?(?:\s+\w+){{0,4}}\s+(?:inside|in|back|behind|there|out|door)"
            rf"|{esc}\s+(?:didn'?t|doesn'?t|won'?t|isn'?t)\s+(?:come|follow|here|coming)"
            rf"|{esc}\s+is\s+still\s+(?:inside|in|there)"
            rf")\b",
            blob,
        )
    )


def roster_names_mentioned_in_text(
    context: Dict[str, Any],
    text: str,
) -> List[str]:
    """World-roster display names that appear in ``text`` (full or first name)."""
    if not isinstance(context, dict):
        return []
    blob = str(text or "")
    if not blob.strip():
        return []
    sm = context.get("state_manager")
    chars = getattr(sm, "characters", None) or {}
    if not isinstance(chars, dict) or not chars:
        return []
    player = str(context.get("user_character") or "").strip().lower()
    candidates: List[str] = []
    for key, data in chars.items():
        if not isinstance(data, dict):
            continue
        name = str(data.get("name") or "").strip()
        if not name:
            continue
        low = name.lower()
        key_low = str(key or "").strip().lower()
        if player and (low == player or key_low == player):
            continue
        candidates.append(name)
    candidates.sort(key=len, reverse=True)
    found: List[str] = []
    claimed: set[str] = set()
    for name in candidates:
        low = name.lower()
        if low in claimed:
            continue
        if re.search(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", blob):
            if not _mention_is_negated(name, blob):
                found.append(name)
                claimed.add(low)
            continue
        parts = name.split()
        if len(parts) >= 2:
            first = parts[0]
            if len(first) >= 3 and re.search(
                rf"(?i)(?<!\w){re.escape(first)}(?!\w)", blob
            ):
                if _mention_is_negated(first, blob) or _mention_is_negated(name, blob):
                    continue
                found.append(name)
                claimed.add(low)
    return found


def kept_out_by_player(context: Dict[str, Any], world_key: str, name: str) -> bool:
    """True after ``/dead``, or ``/remove`` when the player has not named them since."""
    from engine.presence.carried import is_dead_away, was_sent_away

    sm = context.get("state_manager")
    record = sm.get_character(world_key) if sm is not None else None
    if is_dead_away(context, record):
        return True
    return was_sent_away(context, record) and not _player_named_display(context, name)


def _player_named_display(context: Dict[str, Any], name: str) -> bool:
    user_line = str(
        context.get("_turn_user_input") or context.get("user_input") or ""
    )
    mentioned = {
        str(n or "").strip().lower()
        for n in roster_names_mentioned_in_text(context, user_line)
    }
    shown = str(name or "").strip().lower()
    if shown and shown in mentioned:
        return True
    first = shown.split()[0] if shown else ""
    return bool(first) and any(
        n == shown or n.split()[0] == first for n in mentioned if n
    )


def _present_belongs_at_scene(context: Dict[str, Any], world_key: str) -> bool:
    from engine.location import location_index_from_context
    from engine.presence.occupancy import _authored_belongs_at_site

    sm = context.get("state_manager")
    record = sm.get_character(world_key) if sm is not None else None
    scene = str(context.get("scene") or "").strip()
    if not scene or not isinstance(record, dict):
        return False
    return _authored_belongs_at_site(
        record, scene, location_index_from_context(context)
    )


def _present_belongs_elsewhere(context: Dict[str, Any], world_key: str) -> bool:
    from engine.location import location_index_from_context, same_site
    from engine.presence.occupancy import _authored_whereabouts

    sm = context.get("state_manager")
    record = sm.get_character(world_key) if sm is not None else None
    scene = str(context.get("scene") or "").strip()
    if not scene or not isinstance(record, dict):
        return False
    authored = _authored_whereabouts(record)
    if not authored:
        return False
    index = location_index_from_context(context)
    from engine.presence.occupancy import _left_behind_whereabouts

    authored = _left_behind_whereabouts(context).get(world_key, authored)
    return not same_site(authored, scene, index)


def _authored_belongs_at_label(
    context: Dict[str, Any],
    world_key: str,
    label: str,
) -> bool:
    from engine.location import location_index_from_context
    from engine.presence.occupancy import _authored_belongs_at_site

    site = str(label or "").strip()
    sm = context.get("state_manager")
    record = sm.get_character(world_key) if sm is not None else None
    if not site or not isinstance(record, dict):
        return False
    return _authored_belongs_at_site(
        record, site, location_index_from_context(context)
    )


def apply_narrator_present(
    context: Dict[str, Any],
    names: List[str],
    *,
    evidence: str = "narrator_present",
    departed_site: str = "",
) -> Dict[str, Any]:
    """Allowlist and spawn each resolved name that is not already in the scene."""
    if not isinstance(context, dict):
        return {"spawned": [], "dropped": [], "already": [], "left": []}
    spawned: List[str] = []
    dropped: List[Dict[str, str]] = []
    already: List[str] = []
    seen: set[str] = set()
    from engine.presence.occupancy import may_be_met_here

    offered = {key for key, _name in may_be_met_here(context)}
    for raw in names or []:
        name = " ".join(str(raw or "").split())
        if not name or name.lower() == "none":
            continue
        key = resolve_world_entity_key(name, context)
        if not key:
            dropped.append({"name": name, "flag": "entity_not_in_scene"})
            continue
        low = key.lower()
        if low in seen:
            continue
        seen.add(low)
        if is_entity_in_active_scene(key, context):
            already.append(name)
            continue
        if kept_out_by_player(context, key, name):
            dropped.append({"name": name, "flag": "removed_by_player"})
            continue
        belongs_here = _present_belongs_at_scene(context, key)
        brought_from_departed = _authored_belongs_at_label(
            context, key, departed_site
        )
        if (
            _present_belongs_elsewhere(context, key)
            and not belongs_here
            and not brought_from_departed
            and key not in offered
            and not _player_named_display(context, name)
        ):
            dropped.append({"name": name, "flag": "off_site_local"})
            continue
        if belongs_here or key in offered:
            origin = "occupancy"
        elif brought_from_departed:
            origin = "session"
        else:
            origin = "spawn"
        _allow_spawn(context, key, name)
        from engine.ese_apply import apply_ese_ops

        ledger = apply_ese_ops(
            [
                {
                    "type": "spawn_entity",
                    "entity_id": key,
                    "evidence": evidence,
                    "confidence": 0.9,
                    "committed": True,
                    "presence_origin": origin,
                }
            ],
            context,
            persist_changes=False,
        )
        ops = ledger.get("applied_ops") if isinstance(ledger, dict) else None
        committed = any(
            isinstance(op, dict)
            and op.get("type") == "spawn_entity"
            and op.get("committed") is not False
            for op in (ops or [])
        )
        if committed or is_entity_in_active_scene(key, context):
            spawned.append(str((ops or [{}])[0].get("spawned_name") or name) if ops else name)
        else:
            dropped.append({"name": name, "flag": "entity_not_in_scene"})
    return {"spawned": spawned, "dropped": dropped, "already": already, "left": []}


def apply_narrator_remain(
    context: Dict[str, Any],
    names: List[str],
    *,
    evidence: str = "narrator_remain",
) -> Dict[str, Any]:
    """Party-split cast: ``names`` are who stays with the player.

    Spawns missing allowlisted roster names, then despawns scene NPCs not listed.
    Never removes the session player. A list of nobody but newcomers says who
    came in, not that everyone else left at the same moment.
    """
    from engine.context import is_session_player
    from engine.presence.roster import remove_entity_from_active_scene

    were_here = [name for name in names or [] if is_entity_in_active_scene(name, context)]
    cast = apply_narrator_present(context, names, evidence=evidence)
    remain_keys: set[str] = set()
    listed = 0
    for raw in names or []:
        name = " ".join(str(raw or "").split())
        if not name or name.lower() == "none":
            continue
        listed += 1
        key = resolve_world_entity_key(name, context)
        if key and not kept_out_by_player(context, key, name):
            remain_keys.add(key.lower())
    # A list that resolves to nobody is not a party split. Placeholder tags
    # and unknown roles must not empty the people already with the player.
    if listed and not remain_keys or cast["spawned"] and not were_here:
        cast["left"] = []
        return cast
    left: List[str] = []
    for row in list(context.get("characters") or []):
        if not isinstance(row, dict) or is_session_player(row, context):
            continue
        shown = str(row.get("name") or "").strip()
        if not shown:
            continue
        key = resolve_world_entity_key(shown, context) or shown
        if key.lower() in remain_keys:
            continue
        ok, removed = remove_entity_from_active_scene(key, context)
        if ok and removed:
            left.append(str(removed))
    cast["left"] = left
    return cast


def attach_roster_named_in_turn(
    context: Dict[str, Any],
    text: str,
    *,
    evidence: str = "player_named_on_place",
) -> Dict[str, Any]:
    """Spawn roster people the player already named when a place commits."""
    return apply_narrator_present(
        context,
        roster_names_mentioned_in_text(context, text),
        evidence=evidence,
    )
