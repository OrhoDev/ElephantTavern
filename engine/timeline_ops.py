"""
Destructive rewind and branch-from-turn helpers.

Rewind keeps turns 1..N (inclusive) and restores play + memory state as of the end of turn N.
Branch creates a new session with the same truncated history and isolated memory.
"""

from __future__ import annotations

import copy
from typing import Any, Callable, Dict, List, Optional, Tuple


def _turn_no(entry: Dict[str, Any]) -> int:
    try:
        return int(entry.get("turn") or entry.get("turn_count") or 0)
    except (TypeError, ValueError):
        return 0


def truncate_turn_log(turn_log: List[Dict[str, Any]], max_turn: int) -> List[Dict[str, Any]]:
    """Keep only entries whose engine turn number is <= max_turn."""
    out: List[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        if _turn_no(entry) <= max_turn:
            out.append(copy.deepcopy(entry))
    return out


def find_anchor_entry(turn_log: List[Dict[str, Any]], max_turn: int) -> Optional[Dict[str, Any]]:
    anchor = None
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        t = _turn_no(entry)
        if t <= max_turn:
            anchor = entry
        if t >= max_turn:
            break
    return anchor


def post_turn_snapshot_from_entry(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Context slice after this turn completed (from persisted runtime blob)."""
    runtime = entry.get("_runtime") or {}
    if not isinstance(runtime, dict):
        return None
    drafts = runtime.get("draft_contexts") or []
    idx = 0
    try:
        idx = int(entry.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        idx = 0
    if isinstance(drafts, list) and drafts:
        chosen = None
        if 0 <= idx < len(drafts) and isinstance(drafts[idx], dict):
            chosen = drafts[idx]
        elif isinstance(drafts[0], dict):
            chosen = drafts[0]
        if chosen is not None:
            return copy.deepcopy(chosen)
    pre = runtime.get("pre_context")
    if isinstance(pre, dict):
        return copy.deepcopy(pre)
    return None


def rebuild_history_from_turn_log(
    turn_log: List[Dict[str, Any]],
    *,
    panels_to_text: Callable[[Any], str],
) -> List[Dict[str, str]]:
    """Rebuild sliding role-tagged ``history`` from truncated turn log."""
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    hist: List[Dict[str, str]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict) or entry.get("isError"):
            continue
        ui = (entry.get("user_input") or "").strip()
        if ui:
            hist.append(ingest_player_turn(ui))
        panels = entry.get("panels") or []
        nar = panels_to_text(panels) if panels else ""
        if not nar:
            nar = (entry.get("narration_text") or "").strip()
        if nar:
            hist.append(ingest_narrator_turn(nar))
    return hist


def landing_turn(turn_log: List[Dict[str, Any]], max_turn: int) -> int:
    """The turn a rewind to ``max_turn`` ends on: the newest one that is not later.

    Numbers can skip (the opening is turn 0 and counts as a beat), and deleting a
    turn asks for the number before it.
    """
    nums = [_turn_no(e) for e in turn_log or [] if isinstance(e, dict)]
    return max((n for n in nums if n <= max_turn), default=0)


def truncate_event_log(event_log: List[Any], max_turn: int) -> List[Any]:
    if not isinstance(event_log, list):
        return []
    out = []
    for ev in event_log:
        if not isinstance(ev, dict):
            continue
        try:
            t = int(ev.get("turn") or 0)
        except (TypeError, ValueError):
            t = 0
        if t <= max_turn:
            out.append(copy.deepcopy(ev))
    return out


def validate_rewind_target(turn_log: List[Dict[str, Any]], max_turn: int) -> Tuple[bool, str]:
    if max_turn < 0:
        return False, "Invalid turn number."
    if max_turn == 0:
        if not turn_log:
            return False, "No turns to rewind."
        return True, ""
    if max_turn < 1:
        return False, "Turn must be at least 1."
    if not turn_log:
        return False, "No turns to rewind."
    nums = [_turn_no(e) for e in turn_log if isinstance(e, dict)]
    if not nums:
        return False, "No valid turns in session."
    highest = max(nums)
    if max_turn > highest:
        return False, f"Turn {max_turn} does not exist (latest is {highest})."
    return True, ""


def branch_label(parent_label: str, max_turn: int, world: str) -> str:
    base = (parent_label or world or "Session").strip() or "Session"
    return f"{base} — branch @ T{max_turn}"[:200]
