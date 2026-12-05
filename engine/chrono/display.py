"""Narrator-facing clock strings and world_time prompt block."""

from __future__ import annotations

import re
from typing import Any, Dict

from engine.chrono.bands import band_for_minutes

_TIME_HINT_RE = re.compile(
    r"(?i)(?<![a-z0-9])("
    r"what\s+time|clock|o'?clock|noon|midnight|sunrise|sunset|"
    r"morning|evening|tonight|tomorrow|yesterday|"
    r"schedule|appointment|deadline|curfew|"
    r"\d{1,2}:\d{2}"
    r")(?![a-z0-9])"
)

_DOW_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


def format_clock(minutes: int) -> str:
    m = int(minutes) % (24 * 60)
    hh = m // 60
    mm = m % 60
    ampm = "AM" if hh < 12 else "PM"
    hh_12 = hh % 12
    if hh_12 == 0:
        hh_12 = 12
    return f"{hh_12:02d}:{mm:02d} {ampm}"


def get_fuzzy_time_string(time_minutes: int) -> str:
    return band_for_minutes(time_minutes)


def should_surface_time(user_input: str, npc_decisions: str = "", narration: str = "") -> bool:
    blob = f"{user_input} {npc_decisions} {narration}"
    return bool(_TIME_HINT_RE.search(blob))


def chrono_prompt_block(context: Dict[str, Any], user_input: str, npc_decisions: str) -> str:
    """Time-of-day band for the narrator. Day number and clock stay out."""
    del user_input, npc_decisions
    ch = context.get("chrono") or {}
    if not ch.get("enabled", False):
        return ""
    minutes = max(0, min(24 * 60 - 1, int(ch.get("minutes", 0) or 0)))
    band = get_fuzzy_time_string(minutes)
    return f"<world_time>\nTime of day: {band}.\n</world_time>\n"
