"""Merge in-memory character state from a turn snapshot into the live session."""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional


def _roster_key(character: dict) -> str:
    return str(
        character.get("character_id")
        or character.get("char_key")
        or character.get("name")
        or ""
    ).strip().lower()


def merge_character_roster_from_snapshot(
    live_ctx: dict,
    snapshot_ctx: dict,
    *,
    turn_no: Optional[int] = None,
) -> bool:
    """
    Copy stats/conditions/cooldowns from snapshot roster into live context.
    Returns True when any character state changed.
    """
    if not isinstance(live_ctx, dict) or not isinstance(snapshot_ctx, dict):
        return False
    if turn_no is not None:
        live_turn = int(live_ctx.get("turn_count") or 0)
        if live_turn > int(turn_no):
            return False

    live_chars: List[dict] = live_ctx.get("characters") or []
    snap_chars: List[dict] = snapshot_ctx.get("characters") or []
    if not live_chars or not snap_chars:
        return False

    by_key = {_roster_key(c): c for c in live_chars if isinstance(c, dict) and _roster_key(c)}
    changed = False
    for sc in snap_chars:
        if not isinstance(sc, dict):
            continue
        key = _roster_key(sc)
        if not key or key not in by_key:
            continue
        if _merge_character_state(by_key[key], sc):
            changed = True

    snap_world = snapshot_ctx.get("world_state")
    if isinstance(snap_world, str) and snap_world != live_ctx.get("world_state"):
        live_ctx["world_state"] = snap_world
        changed = True
    if "combat_active" in snapshot_ctx and snapshot_ctx.get("combat_active") != live_ctx.get("combat_active"):
        live_ctx["combat_active"] = bool(snapshot_ctx.get("combat_active"))
        changed = True
    return changed


def _merge_character_state(live: dict, source: dict) -> bool:
    changed = False
    src_state = source.get("state") if isinstance(source.get("state"), dict) else {}
    live_state = live.setdefault("state", {})

    for field in ("stats", "conditions", "cooldowns", "status_effects"):
        src_val = src_state.get(field)
        if src_val is None:
            continue
        if live_state.get(field) != src_val:
            live_state[field] = copy.deepcopy(src_val)
            changed = True
    return changed
