"""Merge in-memory character state from a turn snapshot into the live session."""

from __future__ import annotations

import copy
from typing import Dict, List, Optional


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
    Sync live roster membership and stats from an analyst snapshot.
    Adds spawned NPCs, removes despawned NPCs, merges vitals/state for overlap.
    The session player is never dropped even if missing from the snapshot.
    Returns True when roster membership or any character state changed.
    """
    if not isinstance(live_ctx, dict) or not isinstance(snapshot_ctx, dict):
        return False
    if turn_no is not None:
        live_turn = int(live_ctx.get("turn_count") or 0)
        if live_turn != int(turn_no):
            return False

    live_chars: List[dict] = list(live_ctx.get("characters") or [])
    snap_chars: List[dict] = snapshot_ctx.get("characters") or []
    if not snap_chars:
        return False

    from engine.context import is_session_player

    snap_by_key: Dict[str, dict] = {}
    for sc in snap_chars:
        if not isinstance(sc, dict):
            continue
        key = _roster_key(sc)
        if key:
            snap_by_key[key] = sc

    live_by_key: Dict[str, dict] = {}
    for lc in live_chars:
        if not isinstance(lc, dict):
            continue
        key = _roster_key(lc)
        if key:
            live_by_key[key] = lc

    if not snap_by_key:
        return False

    changed = False
    new_roster: List[dict] = []
    seen_keys: set[str] = set()

    for key, sc in snap_by_key.items():
        seen_keys.add(key)
        if key in live_by_key:
            live_c = live_by_key[key]
            if _merge_character_state(live_c, sc):
                changed = True
            new_roster.append(live_c)
        else:
            new_roster.append(copy.deepcopy(sc))
            changed = True

    for key, lc in live_by_key.items():
        if key in seen_keys:
            continue
        if is_session_player(lc, live_ctx):
            new_roster.append(lc)
        else:
            from engine.presence.carried import has_away_sheet, remember_departure

            # A snapshot that already stored the leaving body wins over the
            # older live row. A drop that never stored one is captured here.
            if not has_away_sheet(snapshot_ctx, lc):
                remember_departure(snapshot_ctx, lc)
            changed = True

    live_keys = {_roster_key(c) for c in live_chars if isinstance(c, dict) and _roster_key(c)}
    new_keys = {_roster_key(c) for c in new_roster if isinstance(c, dict) and _roster_key(c)}
    if live_keys != new_keys or len(new_roster) != len(live_chars):
        changed = True

    live_ctx["characters"] = new_roster

    snap_world = snapshot_ctx.get("world_state")
    if isinstance(snap_world, str) and snap_world != live_ctx.get("world_state"):
        live_ctx["world_state"] = snap_world
        changed = True
    if "combat_active" in snapshot_ctx and snapshot_ctx.get("combat_active") != live_ctx.get("combat_active"):
        live_ctx["combat_active"] = bool(snapshot_ctx.get("combat_active"))
        changed = True
    # Deferred analyst mutates chrono on a deep-copied snapshot; publish it or the
    # HUD clock never moves even when time_skip applied on the worker.
    snap_chrono = snapshot_ctx.get("chrono")
    if isinstance(snap_chrono, dict) and snap_chrono != live_ctx.get("chrono"):
        live_ctx["chrono"] = copy.deepcopy(snap_chrono)
        changed = True
    snap_skip = snapshot_ctx.get("_explicit_time_skip_applied")
    if isinstance(snap_skip, dict):
        live_ctx["_explicit_time_skip_applied"] = copy.deepcopy(snap_skip)
        changed = True
    snap_scene = snapshot_ctx.get("scene")
    if isinstance(snap_scene, str) and snap_scene.strip() and snap_scene != live_ctx.get("scene"):
        live_ctx["scene"] = snap_scene
        changed = True
    if "_turn_witnesses" in snapshot_ctx:
        live_ctx["_turn_witnesses"] = copy.deepcopy(snapshot_ctx.get("_turn_witnesses"))
        changed = True
    if "_secret_discoveries" in snapshot_ctx:
        live_ctx["_secret_discoveries"] = copy.deepcopy(snapshot_ctx.get("_secret_discoveries"))
        changed = True
    if "_session_secrets" in snapshot_ctx:
        live_ctx["_session_secrets"] = copy.deepcopy(snapshot_ctx.get("_session_secrets"))
        changed = True
    from engine.presence.carried import CARRIED_SHEETS_KEY

    snap_sheets = snapshot_ctx.get(CARRIED_SHEETS_KEY)
    if isinstance(snap_sheets, dict) and snap_sheets != live_ctx.get(CARRIED_SHEETS_KEY):
        live_ctx[CARRIED_SHEETS_KEY] = copy.deepcopy(snap_sheets)
        changed = True
    return changed


def _merge_character_state(live: dict, source: dict) -> bool:
    changed = False
    src_state = source.get("state") if isinstance(source.get("state"), dict) else {}
    live_state = live.setdefault("state", {})

    for field in ("stats", "conditions", "cooldowns", "status_effects", "status_adjusted", "inventory", "unlocked_techniques"):
        src_val = src_state.get(field)
        if src_val is None:
            continue
        if live_state.get(field) != src_val:
            live_state[field] = copy.deepcopy(src_val)
            changed = True
    src_loc = source.get("location")
    if isinstance(src_loc, dict) and src_loc != live.get("location"):
        live["location"] = copy.deepcopy(src_loc)
        changed = True
    return changed
