"""Story turn numbers: one beat = player input (or continue) + narrator response; regen is not a new beat."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def is_story_turn_entry(entry: Any) -> bool:
    """True for persisted narration beats (drafts), not mechanical command rows."""
    if not isinstance(entry, dict):
        return False
    if bool((entry.get("diagnostics") or {}).get("command_mode")):
        return False
    return isinstance(entry.get("drafts"), list)


def count_story_turns(turn_log: Optional[List[Any]]) -> int:
    return sum(1 for e in (turn_log or []) if is_story_turn_entry(e))


def max_story_turn_number(turn_log: Optional[List[Any]]) -> int:
    best = 0
    for e in turn_log or []:
        if not is_story_turn_entry(e):
            continue
        try:
            best = max(best, int(e.get("turn") or 0))
        except (TypeError, ValueError):
            continue
    return best


def sync_turn_count_from_turn_log(
    context: Optional[Dict[str, Any]],
    turn_log: Optional[List[Any]],
) -> int:
    """Set ``context['turn_count']`` to the latest committed story beat (0 if none)."""
    ctx = context if isinstance(context, dict) else {}
    n = max_story_turn_number(turn_log)
    if n <= 0:
        n = count_story_turns(turn_log)
    ctx["turn_count"] = int(n)
    return int(n)


def next_story_turn_number(turn_log: Optional[List[Any]]) -> int:
    """Number for a new story beat about to be appended."""
    return max_story_turn_number(turn_log) + 1


def apply_turn_count_after_narration(
    context: Dict[str, Any],
    *,
    sampling: Optional[Dict[str, Any]] = None,
    turn_log: Optional[List[Any]] = None,
) -> int:
    """After a successful narrator response: advance or replay turn number (not regen +1)."""
    if sampling and sampling.get("regenerate"):
        replay = int(sampling.get("replay_turn_no") or 0)
        if replay > 0:
            context["turn_count"] = replay
            return replay
    # Prefer turn_log when live session is available (source of truth for beat count).
    if turn_log is not None:
        n = next_story_turn_number(turn_log)
        context["turn_count"] = n
        return n
    context["turn_count"] = int(context.get("turn_count") or 0) + 1
    return int(context["turn_count"])
