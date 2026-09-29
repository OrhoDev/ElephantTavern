"""Opt-in per-turn chrono tick (session customization)."""

from __future__ import annotations

from typing import Any, Dict


def normalize_chrono_pace(ch) -> dict:
    """Freeze the old 5-minute factory tick unless the player opted into a rate."""
    if not isinstance(ch, dict):
        return {}
    if ch.get("tick_opt_in") is True:
        return ch
    ch["tick_opt_in"] = False
    try:
        rate = int(ch.get("minutes_per_turn") or 0)
    except (TypeError, ValueError):
        rate = 0
    if rate == 5:
        ch["minutes_per_turn"] = 0
    return ch


def advance_chrono(context: Dict[str, Any], turns: int = 1) -> dict:
    """Deterministic chrono tick. Called once per completed turn."""
    ch = context.setdefault("chrono", {})
    if not ch.get("enabled", False):
        return ch
    normalize_chrono_pace(ch)
    per_turn = int(ch.get("minutes_per_turn", 0) or 0)
    if per_turn <= 0 or ch.get("tick_opt_in") is not True:
        return ch
    add = max(0, int(turns)) * per_turn
    cur = int(ch.get("minutes", 0)) + add
    day = int(ch.get("day", 1))
    while cur >= 24 * 60:
        cur -= 24 * 60
        day += 1
    ch["minutes"] = cur
    ch["day"] = day
    return ch
