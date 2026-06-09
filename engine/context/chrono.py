from typing import Dict


_TIME_HINT_TOKENS = {
    "time",
    "clock",
    "noon",
    "midnight",
    "sunrise",
    "sunset",
    "morning",
    "evening",
    "night",
    "tomorrow",
    "today",
    "yesterday",
    "later",
    "schedule",
    "appointment",
    "train",
    "bus",
    "deadline",
    "curfew",
    "open",
    "closed",
}

_DOW_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


def format_clock(minutes: int) -> str:
    m = int(minutes) % (24 * 60)
    hh = m // 60
    mm = m % 60
    return f"{hh:02d}:{mm:02d}"


def advance_chrono(context, turns: int = 1) -> Dict:
    """
    Deterministic chrono tick. Called once per completed turn.
    """
    ch = context.setdefault("chrono", {})
    if not ch.get("enabled", False):
        return ch
    per_turn = int(ch.get("minutes_per_turn", 5))
    if per_turn <= 0:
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


def should_surface_time(user_input: str, npc_decisions: str = "", narration: str = "") -> bool:
    blob = f"{user_input} {npc_decisions} {narration}".lower()
    return any(tok in blob for tok in _TIME_HINT_TOKENS)


def chrono_prompt_block(context, user_input: str, npc_decisions: str) -> str:
    """Authoritative in-world clock when chrono tracking is enabled."""
    ch = context.get("chrono") or {}
    if not ch.get("enabled", False):
        return ""
    day = max(1, int(ch.get("day", 1)))
    minutes = max(0, min(24 * 60 - 1, int(ch.get("minutes", 0))))
    start_weekday = int(ch.get("start_weekday", 0)) % 7
    dow = _DOW_NAMES[(start_weekday + day - 1) % 7]
    salient = should_surface_time(user_input, npc_decisions, "")
    extra = (
        "This turn is time-sensitive — reflect the clock in prose when it matters."
        if salient
        else "Use this clock for continuity; mention time only when it naturally matters."
    )
    return f"""<world_time>
Day: {day} ({dow})
Clock: {format_clock(minutes)}
{extra}
</world_time>
"""
