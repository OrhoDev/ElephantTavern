import re
from typing import Any, Dict, List, Optional


# Indexed like chrono.start_weekday / the HUD: 0 = Sunday.
_WEEKDAY_NAMES = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)
_WEEKDAY_ALT = "|".join(_WEEKDAY_NAMES)
_DAY_MINUTES = 24 * 60

# Elapsed story time only — invitations ("next week?", "free on Thursday") must not skip.
_ELAPSED_TIME_RE = re.compile(
    r"(?ix)"
    r"(?:"
    r"\bspend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?(?:day|night|week|weekend|month)\b"
    r"|\bthe\s+week\s+(?:passes|passed|goes\s+by|went\s+by|drags|melt(?:s|ed)|blurs|blurred)\b"
    r"|\b(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
    r"(?:hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)\b"
    r"|\buntil\s+it'?s\s+finally\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|\bby\s+the\s+time\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|\bthe\s+next\s+(?:morning|dawn|evening|night|day)\b"
    r"|\bnext\s+(?:morning|dawn|evening|night|day)\b"
    r"|\bwake(?:s|d)?\s+up\b"
    r"|\bslept\b"
    r"|\bsleep(?:s|ing)?\s+(?:in|through|until)\b"
    r"|\btime\s+(?:skip|skips|skipped|passes|passed|advances|advanced)\b"
    r"|\bskip(?:s|ped|ping)?\s+(?:ahead|forward|to)\b"
    r"|\bfast[- ]forward\b"
    r")"
)
_EXPLICIT_COUNTED_SPAN = re.compile(
    r"(?i)\b(a|an|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
    r"(hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)\b"
)
_LANDING_WEEKDAY_PATTERNS = (
    re.compile(rf"(?i)\buntil\s+it'?s\s+finally\s+({_WEEKDAY_ALT})\b"),
    re.compile(rf"(?i)\bit'?s\s+finally\s+({_WEEKDAY_ALT})\b"),
    re.compile(rf"(?i)\bby\s+the\s+time\s+({_WEEKDAY_ALT})\b"),
    re.compile(rf"(?i)\b(?:until|by)\s+({_WEEKDAY_ALT})\b"),
    re.compile(rf"(?i)\bpreparing\s+(?:themselves\s+)?for\s+({_WEEKDAY_ALT})\b"),
    re.compile(rf"(?i)\b({_WEEKDAY_ALT})\s+(?:evening|morning|afternoon|night|nightfall)\b"),
    re.compile(rf"(?i)\b({_WEEKDAY_ALT})\s+(?:rolls\s+around|arrives|arrived)\b"),
)
_SPEND_WEEK_RE = re.compile(
    r"(?i)\bspend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?week\b"
)
_SPEND_WEEKEND_RE = re.compile(
    r"(?i)\bspend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?weekend\b"
)
_SPEND_DAY_RE = re.compile(
    r"(?i)\bspend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?(?:day|night)\b"
)
_NEXT_MORNING_RE = re.compile(r"(?i)\b(?:the\s+)?next\s+(?:morning|dawn)\b")
_NEXT_EVENING_RE = re.compile(r"(?i)\b(?:the\s+)?next\s+(?:evening|night)\b")
_NEXT_DAY_RE = re.compile(r"(?i)\b(?:the\s+)?next\s+day\b")
_CLOCK_OCLOCK_RE = re.compile(
    r"(?i)\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})"
    r"\s*o'?clock(?:\s*(in\s+the\s+)?(morning|afternoon|evening|night)|(\s*(am|pm)))?\b"
)
_CLOCK_SPOKEN_HM_RE = re.compile(
    r"(?i)\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})"
    r"[\s\-]+(?:oh|o)[\s\-]+"
    r"(zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})\b"
)
_CLOCK_MERIDIEM_RE = re.compile(
    r"(?i)\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b"
)
_CLOCK_24H_RE = re.compile(r"(?i)\b([01]?\d|2[0-3]):([0-5]\d)\b")
_CLOCK_TOKEN = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})"
    r"(?::[0-5]\d)?\s*(?:a\.?m\.?|p\.?m\.?|o'?clock)|midnight|noon"
)
_UNTIL_CLOCK_RE = re.compile(
    rf"(?ix)\b(?:until|till)\s+(?:it'?s\s+)?(?:past\s+)?(?:{_CLOCK_TOKEN})\b"
)
_PLANNING_SKIP_RE = re.compile(
    r"(?ix)\b(?:want\s+to|wanna|should\s+we|how\s+about|would\s+you\s+like|"
    r"maybe\s+we|free\s+until)\b"
)
_DAY_PART_RE = re.compile(
    r"(?i)\b(late\s+night|midnight|morning|dawn|sunrise|afternoon|noon|midday|"
    r"evening|tonight|nightfall|after\s+dark|dinner(?:\s+time)?)\b"
)
_DAY_PART_MINUTES = {
    "morning": 9 * 60,
    "dawn": 6 * 60,
    "sunrise": 6 * 60,
    "afternoon": 15 * 60,
    "noon": 12 * 60,
    "midday": 12 * 60,
    "evening": 19 * 60,
    "tonight": 19 * 60,
    "nightfall": 19 * 60,
    "after dark": 20 * 60,
    "dinner": 19 * 60,
    "dinnertime": 19 * 60,
    "dinner time": 19 * 60,
    "late night": 23 * 60,
    "midnight": 0,
}
_WORD_COUNTS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}


def _parse_count_token(token: str) -> int:
    t = str(token or "").strip().lower()
    if t in _WORD_COUNTS:
        return int(_WORD_COUNTS[t])
    try:
        return max(0, int(t))
    except (TypeError, ValueError):
        return 0


def _chrono_weekday_index(context: Optional[Dict[str, Any]]) -> int:
    ch = (context or {}).get("chrono") if isinstance(context, dict) else {}
    if not isinstance(ch, dict):
        ch = {}
    start_weekday = int(ch.get("start_weekday") or 0) % 7
    day = max(1, int(ch.get("day") or 1))
    return (start_weekday + day - 1) % 7


def _days_until_weekday(target_name: str, context: Optional[Dict[str, Any]]) -> int:
    target = _WEEKDAY_NAMES.index(str(target_name or "").strip().lower())
    current = _chrono_weekday_index(context)
    days_ahead = (target - current) % 7
    if days_ahead == 0:
        days_ahead = 7
    return days_ahead


def _extract_landing_weekday(blob: str) -> Optional[str]:
    for pattern in _LANDING_WEEKDAY_PATTERNS:
        m = pattern.search(blob)
        if m:
            return m.group(1).lower()
    return None


def _day_part_minutes(blob: str) -> Optional[int]:
    m = _DAY_PART_RE.search(blob)
    if not m:
        return None
    key = re.sub(r"\s+", " ", m.group(1).lower().strip())
    return _DAY_PART_MINUTES.get(key)


def _apply_day_part(clock_minutes: int, blob: str) -> int:
    """If prose says evening/morning and the clock is 1–11, shift into that half-day."""
    part = _day_part_minutes(blob)
    if part is None:
        return clock_minutes
    hour = (clock_minutes // 60) % 24
    mins = clock_minutes % 60
    part_hour = part // 60
    if part_hour >= 17 and 1 <= hour <= 11:
        return (hour + 12) * 60 + mins
    if part_hour < 12 and hour >= 12:
        return (hour - 12) * 60 + mins
    return clock_minutes


def _sentence_around(blob: str, start: int, end: int) -> str:
    lo = max(blob.rfind(".", 0, start), blob.rfind("!", 0, start), blob.rfind("?", 0, start))
    hi_candidates = [i for i in (blob.find(".", end), blob.find("!", end), blob.find("?", end)) if i >= 0]
    hi = min(hi_candidates) if hi_candidates else len(blob)
    return blob[(lo + 1 if lo >= 0 else 0): hi + 1]


def _until_clock_is_elapsed(blob: str) -> bool:
    """True for 'until past 1 AM' / 'until it's 1:00 a.m.' as happened time, not plans."""
    for m in _UNTIL_CLOCK_RE.finditer(blob):
        sent = _sentence_around(blob, m.start(), m.end())
        if "?" in sent or _PLANNING_SKIP_RE.search(sent):
            continue
        return True
    return False


def _minutes_forward_to_clock(context: Optional[Dict[str, Any]], target: int) -> int:
    ch = (context or {}).get("chrono") if isinstance(context, dict) else {}
    if not isinstance(ch, dict):
        ch = {}
    try:
        current = int(ch.get("minutes") or 0) % _DAY_MINUTES
    except (TypeError, ValueError):
        current = 0
    dest = max(0, min(_DAY_MINUTES - 1, int(target)))
    delta = (dest - current) % _DAY_MINUTES
    return _DAY_MINUTES if delta == 0 else delta


def _extract_clock_minutes(blob: str) -> Optional[int]:
    """Named clock in the skip blob → minutes from midnight, or None."""
    m = _CLOCK_SPOKEN_HM_RE.search(blob)
    if m:
        hour = _parse_count_token(m.group(1))
        minute_tok = str(m.group(2) or "").strip().lower()
        if minute_tok in {"oh", "o", "zero"}:
            mins = 0
        else:
            mins = _parse_count_token(minute_tok)
        if hour <= 0 or mins > 59:
            return None
        if hour == 12:
            hour24 = 0
        else:
            hour24 = hour
        raw = hour24 * 60 + mins
        shifted = _apply_day_part(raw, blob)
        if shifted == raw and 5 <= hour <= 11:
            raw = (hour + 12) * 60 + mins
            return raw
        return shifted
    m = _CLOCK_OCLOCK_RE.search(blob)
    if m:
        hour = _parse_count_token(m.group(1))
        if hour <= 0:
            return None
        if hour == 12:
            hour24 = 0
        else:
            hour24 = hour
        period = (m.group(3) or m.group(5) or "").strip().lower()
        if period in {"afternoon", "evening", "night"} or period.replace(".", "") == "pm":
            if hour24 < 12:
                hour24 += 12
        elif period in {"morning"} or period.replace(".", "") == "am":
            if hour24 == 12:
                hour24 = 0
        else:
            raw = hour24 * 60
            shifted = _apply_day_part(raw, blob)
            if shifted != raw:
                return shifted
            if 5 <= hour <= 11:
                hour24 = hour + 12
            elif hour == 12:
                hour24 = 12
        return hour24 * 60
    m = _CLOCK_MERIDIEM_RE.search(blob)
    if m:
        hour = int(m.group(1))
        mins = int(m.group(2) or 0)
        if hour > 12 or mins > 59:
            return None
        period = (m.group(3) or "").lower().replace(".", "")
        if period.startswith("p"):
            if hour != 12:
                hour += 12
        elif hour == 12:
            hour = 0
        return hour * 60 + mins
    m = _CLOCK_24H_RE.search(blob)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    return _day_part_minutes(blob)


def _format_clock_label(minutes: int) -> str:
    mins = max(0, min(_DAY_MINUTES - 1, int(minutes)))
    h24 = mins // 60
    mm = mins % 60
    suffix = "AM" if h24 < 12 else "PM"
    h12 = h24 % 12
    if h12 == 0:
        h12 = 12
    return f"{h12}:{mm:02d} {suffix}"


def estimate_explicit_time_skip(
    text: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Structured skip for elapsed language only. None for invitations/plans."""
    blob = str(text or "").strip()
    until_clock = _until_clock_is_elapsed(blob)
    if not blob or not (_ELAPSED_TIME_RE.search(blob) or until_clock):
        return None

    weekday = _extract_landing_weekday(blob)
    clock_minutes = _extract_clock_minutes(blob)
    minutes_passed: Optional[int] = None
    source = "elapsed"

    if weekday:
        minutes_passed = _days_until_weekday(weekday, context) * _DAY_MINUTES
        source = "weekday_landing"
    else:
        counted = _EXPLICIT_COUNTED_SPAN.search(blob)
        if counted:
            n = _parse_count_token(counted.group(1))
            unit = counted.group(2).lower()
            if n > 0:
                if unit.startswith("hour"):
                    minutes_passed = n * 60
                elif unit.startswith("week"):
                    minutes_passed = n * 7 * _DAY_MINUTES
                else:
                    minutes_passed = n * _DAY_MINUTES
                source = "counted_span"
        if minutes_passed is None and _SPEND_WEEK_RE.search(blob):
            minutes_passed = 7 * _DAY_MINUTES
            source = "spend_week"
        elif minutes_passed is None and _SPEND_WEEKEND_RE.search(blob):
            minutes_passed = 2 * _DAY_MINUTES
            source = "spend_weekend"
        elif minutes_passed is None and _SPEND_DAY_RE.search(blob):
            minutes_passed = 12 * 60
            source = "spend_day"
        elif minutes_passed is None and _NEXT_MORNING_RE.search(blob):
            minutes_passed = 10 * 60
            source = "next_morning"
        elif minutes_passed is None and _NEXT_EVENING_RE.search(blob):
            minutes_passed = 12 * 60
            source = "next_evening"
        elif minutes_passed is None and _NEXT_DAY_RE.search(blob):
            minutes_passed = _DAY_MINUTES
            source = "next_day"

    if minutes_passed is None and until_clock and clock_minutes is not None:
        minutes_passed = _minutes_forward_to_clock(context, clock_minutes)
        source = "clock_landing"

    if not minutes_passed or minutes_passed <= 0:
        return None

    label_parts: List[str] = []
    if weekday:
        label_parts.append(weekday.capitalize())
    if clock_minutes is not None:
        label_parts.append(_format_clock_label(clock_minutes))
    label = ", ".join(label_parts)
    if not label:
        if minutes_passed >= _DAY_MINUTES and minutes_passed % _DAY_MINUTES == 0:
            days = minutes_passed // _DAY_MINUTES
            label = f"{days} day{'s' if days != 1 else ''} later"
        elif minutes_passed >= 60 and minutes_passed % 60 == 0:
            hours = minutes_passed // 60
            label = f"{hours} hour{'s' if hours != 1 else ''} later"
        else:
            label = f"{minutes_passed} min later"

    return {
        "minutes_passed": int(minutes_passed),
        "target_clock_minutes": clock_minutes,
        "weekday": weekday,
        "source": source,
        "label": label,
    }


def estimate_explicit_time_skip_minutes(
    text: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    """Return minutes for unambiguous elapsed skip language, or None when unclear."""
    est = estimate_explicit_time_skip(text, context)
    if not est:
        return None
    return int(est["minutes_passed"])


def maybe_inject_explicit_time_skip(
    message: str,
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """If the extractor omitted a clear skip, add a Python-owned time_skip op."""
    rows = list(extractions or [])
    if any(str(e.get("type") or "") == "time_skip" for e in rows if isinstance(e, dict)):
        return rows
    if _explicit_time_skip_already_applied(context):
        return rows
    est = estimate_explicit_time_skip(message, context)
    if not est:
        return rows
    mins = int(est.get("minutes_passed") or 0)
    if mins <= 0:
        return rows
    rows.append(
        {
            "type": "time_skip",
            "minutes_passed": mins,
            "confidence": 0.95,
            "evidence": "explicit_time_language",
            "source": "python_heuristic",
            "label": est.get("label") or "",
            "weekday": est.get("weekday"),
            "target_clock_minutes": est.get("target_clock_minutes"),
        }
    )
    return rows


def _explicit_time_skip_already_applied(context: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(context, dict):
        return False
    marker = context.get("_explicit_time_skip_applied")
    if not isinstance(marker, dict):
        return False
    try:
        return int(marker.get("turn") or -1) == int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        return False


def commit_time_skip(
    context: Dict[str, Any],
    minutes_passed: int,
    *,
    weekday: Any = None,
    target_clock_minutes: Any = None,
    label: str = "",
    source: str = "python_heuristic",
) -> Optional[Dict[str, Any]]:
    """Single chrono writer for skip language and ESE ``time_skip``.

    Advances live ``chrono`` immediately so the HUD does not wait on deferred
    extract. Marks the turn so a later ESE apply cannot double-count minutes.
    """
    if not isinstance(context, dict):
        return None
    if _explicit_time_skip_already_applied(context):
        return None
    try:
        mins = int(minutes_passed or 0)
    except (TypeError, ValueError):
        mins = 0
    if mins <= 0:
        return None
    from engine.memory_store import advance_world_clock

    advance_world_clock(
        context.get("memory_session_id") or context.get("session_id"),
        mins,
        context,
    )
    clock_mins = None
    if target_clock_minutes is not None:
        try:
            clock_mins = max(0, min(_DAY_MINUTES - 1, int(target_clock_minutes)))
        except (TypeError, ValueError):
            clock_mins = None
        if clock_mins is not None:
            ch = context.setdefault("chrono", {})
            ch["minutes"] = clock_mins
    marker = {
        "minutes_passed": mins,
        "turn": int(context.get("turn_count") or 0),
        "source": str(source or "python_heuristic"),
        "weekday": weekday,
        "target_clock_minutes": clock_mins,
        "label": str(label or ""),
    }
    context["_explicit_time_skip_applied"] = marker
    from engine.memory_store import sync_world_clock_from_chrono

    sync_world_clock_from_chrono(context)
    return dict(marker)


def commit_clock_set(
    context: Dict[str, Any],
    minutes_from_midnight: int,
    *,
    label: str = "",
    source: str = "slash_time",
) -> Optional[Dict[str, Any]]:
    """Set live chrono to an absolute clock (``/time`` / ``/clock``) without skip semantics."""
    if not isinstance(context, dict):
        return None
    try:
        mins = max(0, min(_DAY_MINUTES - 1, int(minutes_from_midnight)))
    except (TypeError, ValueError):
        return None
    ch = context.setdefault("chrono", {})
    ch["minutes"] = mins
    from engine.memory_store import sync_world_clock_from_chrono

    sync_world_clock_from_chrono(context)
    return {
        "target_clock_minutes": mins,
        "turn": int(context.get("turn_count") or 0),
        "source": str(source or "slash_time"),
        "label": str(label or ""),
    }


def apply_explicit_time_skip_to_context(
    context: Dict[str, Any],
    *,
    user_input: str = "",
    narration: str = "",
) -> Optional[Dict[str, Any]]:
    """Advance live chrono immediately for unambiguous skip language.

    Deferred analyst often finishes after the UI stops polling; clock jumps must
    not wait on that path. Marks the turn so deferred extract cannot double-apply.
    """
    if not isinstance(context, dict):
        return None
    if _explicit_time_skip_already_applied(context):
        marker = context.get("_explicit_time_skip_applied")
        return dict(marker) if isinstance(marker, dict) else None
    est = estimate_explicit_time_skip(
        f"{user_input or ''}\n{narration or ''}",
        context,
    )
    if not est:
        return None
    return commit_time_skip(
        context,
        int(est.get("minutes_passed") or 0),
        weekday=est.get("weekday"),
        target_clock_minutes=est.get("target_clock_minutes"),
        label=str(est.get("label") or ""),
        source=str(est.get("source") or "python_heuristic"),
    )
