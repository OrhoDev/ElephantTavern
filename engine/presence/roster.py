"""Active scene roster mutations (spawn / despawn)."""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional, Tuple

from engine.context import get_active_character, is_session_player


def resolve_world_entity_key(entity_ref: str, context: Dict[str, Any]) -> Optional[str]:
    """Resolve a world characters.json key or display name to the roster key."""
    sm = context.get("state_manager")
    if sm is None:
        return None
    ref = str(entity_ref or "").strip()
    if not ref:
        return None
    chars = getattr(sm, "characters", {}) or {}
    if ref in chars:
        return ref
    from engine.analyst.extract import names_overlap

    low = ref.lower()
    named = {
        key: str(data.get("name") or "").strip()
        for key, data in chars.items()
        if isinstance(data, dict)
    }
    for key in chars:
        if str(key).lower() == low or named.get(key, "").lower() == low:
            return key
    for key, name in named.items():
        if name and names_overlap(ref, name):
            return key
    found = sm.get_character(ref)
    if not found or not isinstance(found, dict):
        return None
    found_name = str(found.get("name") or "").strip().lower()
    for key, data in chars.items():
        if not isinstance(data, dict):
            continue
        if data is found:
            return str(key)
        dn = str(data.get("name") or "").strip().lower()
        if found_name and dn == found_name:
            return str(key)
    return None


def is_entity_in_active_scene(entity_ref: str, context: Dict[str, Any]) -> bool:
    sm = context.get("state_manager")
    key = resolve_world_entity_key(entity_ref, context)
    if not sm or not key:
        return False
    char = sm.get_character(key)
    if not char or not isinstance(char, dict):
        return False
    name = str(char.get("name") or key).strip()
    return get_active_character(context, name) is not None


def add_entity_to_active_scene(
    entity_ref: str,
    context: Dict[str, Any],
    *,
    origin: str = "spawn",
    raise_dead: bool = False,
) -> Tuple[bool, Optional[str]]:
    """Append a world character to context['characters'] (same effect as /spawn).

    Somebody ``/dead`` took out is refused unless the player asked for them.
    """
    sm = context.get("state_manager")
    key = resolve_world_entity_key(entity_ref, context)
    if not sm or not key:
        return False, None
    char = sm.get_character(key)
    if not char or not isinstance(char, dict):
        return False, None
    if is_entity_in_active_scene(key, context):
        return False, str(char.get("name") or key)
    from engine.presence.carried import apply_carried_sheet, is_dead_away, was_companion

    if is_dead_away(context, char) and not raise_dead:
        return False, None
    row = copy.deepcopy(char)
    if origin:
        # A companion who was away is a companion again, however they come back.
        row["_presence_origin"] = "session" if was_companion(context, row) else str(origin)
    apply_carried_sheet(context, row)
    context.setdefault("characters", []).append(row)
    return True, str(char.get("name") or key)


def remove_entity_from_active_scene(
    entity_ref: str,
    context: Dict[str, Any],
    *,
    allow_player: bool = False,
) -> Tuple[bool, Optional[str]]:
    """Remove a character from context['characters'] (same effect as /remove)."""
    key = resolve_world_entity_key(entity_ref, context)
    sm = context.get("state_manager")
    if not sm or not key:
        target = get_active_character(context, str(entity_ref or ""))
    else:
        char = sm.get_character(key)
        target = get_active_character(context, str((char or {}).get("name") or key))
    if not target:
        return False, None
    if not allow_player and is_session_player(target, context):
        return False, None
    roster = context.get("characters") or []
    idx = next((i for i, c in enumerate(roster) if c is target), None)
    if idx is None:
        return False, None
    removed = roster.pop(idx)
    from engine.presence.carried import remember_departure

    remember_departure(context, removed)
    return True, str(removed.get("name") or entity_ref)
