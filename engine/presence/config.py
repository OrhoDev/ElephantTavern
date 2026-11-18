"""Session and world knobs for occupancy encounters."""

from __future__ import annotations

from typing import Any, Dict

DEFAULT_MAX_ARRIVALS = 2
DEFAULT_COOLDOWN_TURNS = 0


def encounters_enabled(context: Dict[str, Any]) -> bool:
    """Session flag, with a safe default for saves made before the flag existed."""
    systems = context.get("systems") or {}
    flag = systems.get("encounters")
    if isinstance(flag, bool):
        return flag
    from engine.dm_sandbox import is_character_dm_session

    if is_character_dm_session(context) or context.get("memory_isolated"):
        return False
    return True


def encounter_max_arrivals(context: Dict[str, Any]) -> int:
    systems = context.get("systems") or {}
    raw = systems.get("encounter_max_arrivals", DEFAULT_MAX_ARRIVALS)
    try:
        n = int(raw)
    except (TypeError, ValueError):
        n = DEFAULT_MAX_ARRIVALS
    return max(0, n)


def encounter_cooldown_turns(context: Dict[str, Any]) -> int:
    systems = context.get("systems") or {}
    raw = systems.get("encounter_cooldown_turns", DEFAULT_COOLDOWN_TURNS)
    try:
        n = int(raw)
    except (TypeError, ValueError):
        n = DEFAULT_COOLDOWN_TURNS
    return max(0, n)


def encounter_chance_from_record(
    record: Dict[str, Any],
    *,
    live_here: bool = False,
) -> float:
    """World character card ``encounter_chance`` in [0, 1].

    Missing chance means: **1.0** when they already belong at this site
    (authored/live whereabouts), else **0.0** for true barge-in. Authors opt
    wanderers in by setting ``encounter_chance`` — no per-location ban list.
    """
    if not isinstance(record, dict):
        return 1.0 if live_here else 0.0
    raw = record.get("encounter_chance")
    if raw is None:
        return 1.0 if live_here else 0.0
    try:
        p = float(raw)
    except (TypeError, ValueError):
        return 1.0 if live_here else 0.0
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    return p


def encounter_priority_from_record(record: Dict[str, Any]) -> int:
    if not isinstance(record, dict):
        return 0
    raw = record.get("encounter_priority")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0
