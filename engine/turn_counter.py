"""Player turn counter: one increment per user message + narrator response (not regen/continue)."""

from __future__ import annotations

from typing import Any, Dict, Optional


def should_advance_player_turn_count(
    context: Optional[Dict[str, Any]],
    sampling: Optional[Dict[str, Any]] = None,
) -> bool:
    """True when this completed narration starts a new numbered player turn."""
    from engine.continuation import is_continuation_turn

    if is_continuation_turn(context):
        return False
    if isinstance(sampling, dict) and sampling.get("regenerate"):
        return False
    return True
