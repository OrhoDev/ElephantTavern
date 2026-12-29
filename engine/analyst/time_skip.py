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
    r"\bspend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?(?:day|night|morning|afternoon|evening|week|weekend|month)\b"
    r"|\bthe\s+week\s+(?:passes|passed|goes\s+by|went\s+by|drags|melt(?:s|ed)|blurs|blurred)\b"
    r"|\b(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
    r"(?:hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)\b"
    r"|\buntil\s+it(?:'s|\s+is)\s+finally\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|morning|dawn|afternoon|evening|night|midnight)\b"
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
    r"(?i)\bspend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?(?:day|night|morning|afternoon|evening)\b"
)
_UNTIL_FINALLY_DAYPART_RE = re.compile(
    r"(?i)\buntil\s+it(?:'s|\s+is)\s+finally\s+(morning|dawn|afternoon|evening|night|midnight)\b"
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


_UNTIL_FINALLY_WEEKDAY_RE = re.compile(
    rf"(?i)\buntil\s+it'?s\s+finally\s+({_WEEKDAY_ALT})\b"
)
_SLEEP_WAKE_RE = re.compile(
    r"(?i)\b(?:wake(?:s|d)?\s+up|slept|sleep(?:s|ing)?\s+(?:in|through|until))\b"
)


def _turn_blob_from_analyst_message(
    message: str,
    context: Optional[Dict[str, Any]] = None,
) -> str:
    if isinstance(context, dict):
        ui = context.get("_turn_user_input")
        if ui is not None:
            narr = context.get("_turn_narration") or ""
            return f"{ui or ''}\n{narr or ''}".strip()
    msg = str(message or "")
    for tag in ("canonical_frame", "recent_history", "memory_slice", "analyst_episodic"):
        msg = re.sub(rf"(?is)<{tag}>.*?</{tag}>", "", msg)
    return msg.strip()


def _trigger_sentence(blob: str, est: Dict[str, Any]) -> str:
    source = str(est.get("source") or "")
    patterns: List[Any] = []
    if source == "counted_span":
        patterns = [_EXPLICIT_COUNTED_SPAN]
    elif source == "next_morning":
        patterns = [_NEXT_MORNING_RE]
    elif source == "next_evening":
        patterns = [_NEXT_EVENING_RE]
    elif source == "next_day":
        patterns = [_NEXT_DAY_RE]
    elif source == "spend_week":
        patterns = [_SPEND_WEEK_RE]
    elif source == "spend_weekend":
        patterns = [_SPEND_WEEKEND_RE]
    elif source == "spend_day":
        patterns = [_SPEND_DAY_RE]
    elif source == "weekday_landing":
        patterns = list(_LANDING_WEEKDAY_PATTERNS)
    elif source == "clock_landing":
        patterns = [_UNTIL_CLOCK_RE]
    else:
        patterns = [_ELAPSED_TIME_RE]
    for pattern in patterns:
        m = pattern.search(blob)
        if m:
            return _sentence_around(blob, m.start(), m.end())
    return blob[:500]


def _tier_b_sentence_blocked(blob: str, est: Dict[str, Any]) -> bool:
    sent = _trigger_sentence(blob, est)
    if "?" in sent:
        return True
    if _PLANNING_SKIP_RE.search(sent):
        return True
    if re.search(
        r"(?ix)\b(?:is|are)\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+days?\s+later\b",
        sent,
    ):
        return True
    return False


def _estimate_time_skip_candidate(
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

    spend_week = bool(_SPEND_WEEK_RE.search(blob))
    if weekday and (
        _UNTIL_FINALLY_WEEKDAY_RE.search(blob)
        or (spend_week and re.search(r"(?i)\bas usual\b", blob))
    ):
        minutes_passed = _days_until_weekday(weekday, context) * _DAY_MINUTES
        source = "weekday_landing"
    elif spend_week:
        minutes_passed = 7 * _DAY_MINUTES
        source = "spend_week"
    elif _SPEND_WEEKEND_RE.search(blob):
        minutes_passed = 2 * _DAY_MINUTES
        source = "spend_weekend"
    elif weekday:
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
        if minutes_passed is None and _UNTIL_FINALLY_DAYPART_RE.search(blob):
            dp = _UNTIL_FINALLY_DAYPART_RE.search(blob).group(1).lower()
            dp_mins = _DAY_PART_MINUTES.get(dp)
            if dp_mins is not None:
                clock_minutes = dp_mins
                minutes_passed = _minutes_forward_to_clock(context, dp_mins)
                source = "clock_landing"
        if minutes_passed is None and _SPEND_DAY_RE.search(blob):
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


def classify_time_skip_tier(
    est: Optional[Dict[str, Any]],
    blob: str,
) -> Optional[str]:
    """Tier A auto-commits; Tier B affirmed in analyst extract (or narrow Python fallback)."""
    if not est or not blob.strip():
        return None
    source = str(est.get("source") or "")
    if source in ("spend_week", "spend_weekend"):
        return "A"
    if _UNTIL_FINALLY_WEEKDAY_RE.search(blob) or _UNTIL_FINALLY_DAYPART_RE.search(blob):
        return "A"
    if source == "clock_landing" and _until_clock_is_elapsed(blob):
        return "A"
    if source == "spend_day" and _SLEEP_WAKE_RE.search(blob):
        return "A"
    if source == "weekday_landing":
        if _SPEND_WEEK_RE.search(blob) or _SPEND_WEEKEND_RE.search(blob):
            return "A"
        if _UNTIL_FINALLY_WEEKDAY_RE.search(blob):
            return "A"
        if _tier_b_sentence_blocked(blob, est):
            return None
        return "B"
    if source in ("counted_span", "next_morning", "next_evening", "next_day"):
        if _tier_b_sentence_blocked(blob, est):
            return None
        return "B"
    if source == "spend_day":
        if _tier_b_sentence_blocked(blob, est):
            return None
        return "B"
    if source == "clock_landing":
        if _tier_b_sentence_blocked(blob, est):
            return None
        return "B"
    if _tier_b_sentence_blocked(blob, est):
        return None
    return "B"


def _tier_b_performed_montage(blob: str, est: Dict[str, Any]) -> bool:
    """Narrow fallback when analyst did not run (no separate classifier)."""
    if _tier_b_sentence_blocked(blob, est):
        return False
    sent = _trigger_sentence(blob, est).lower()
    if re.search(r"\bdays?\s+later\b", sent):
        if re.search(r"\b(had|was|were|finally|opened|stopped|arrived|woke|ended)\b", sent):
            return True
    return False


def build_time_skip_extractor_hint(
    blob: str,
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """Tier-B only: ask extract for yes/no time_skip; Python owns minutes."""
    est = _estimate_time_skip_candidate(blob, context)
    if not est:
        return ""
    tier = classify_time_skip_tier(est, str(blob or "").strip())
    if tier != "B":
        return ""
    est = dict(est)
    est["match_sentence"] = _trigger_sentence(str(blob or "").strip(), est)
    from engine.context.prompt_system import get_prompt_library_section

    policy = get_prompt_library_section(
        "time_elapsed_classifier",
        default="Reject plans and invitations; affirm performed montage only.",
    )
    return (
        "\nTIME SKIP CANDIDATE (tier B — yes/no only):\n"
        f"Matched sentence: {est.get('match_sentence')}\n"
        f"Estimated story-time jump (~{est.get('minutes_passed')} minutes — do not put minutes in JSON): "
        f"pick an elapsed band only.\n"
        f"{policy.strip()}\n"
        'If story time actually advanced, emit exactly one {"type":"time_skip","confidence":0.0-1.0,"elapsed":"next_phase"|"overnight"} . '
        "Do not emit minutes_passed or multi_day here. "
        "Use overnight only for clear sleep-through-night; otherwise next_phase.\n"
        "Otherwise omit time_skip.\n"
    )


def apply_regex_to_time_skip_extractions(
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
    *,
    user_input: str = "",
    narration: str = "",
) -> List[Dict[str, Any]]:
    """Fill time_skip rows from regex estimate; drop blocked tier-B affirmations."""
    from engine.chrono_commit import normalize_elapsed

    rows = list(extractions or [])
    blob = f"{user_input or ''}\n{narration or ''}".strip()
    if not blob:
        return rows
    est = _estimate_time_skip_candidate(blob, context)
    tier = classify_time_skip_tier(est, blob) if est else None
    out: List[Dict[str, Any]] = []
    for row in rows:
        if str(row.get("type") or "") != "time_skip":
            out.append(row)
            continue
        if not est or tier is None:
            continue
        if tier == "B" and _tier_b_sentence_blocked(blob, est):
            continue
        elapsed = normalize_elapsed(row.get("elapsed"), tier=tier)
        if tier == "B" and elapsed == "same_scene":
            continue
        if tier == "B" and not elapsed:
            elapsed = "next_phase"
        enriched = dict(row)
        enriched["minutes_passed"] = int(est.get("minutes_passed") or 0)
        enriched["weekday"] = est.get("weekday")
        enriched["target_clock_minutes"] = est.get("target_clock_minutes")
        enriched["label"] = est.get("label") or ""
        enriched["source"] = "analyst_extract"
        enriched["tier"] = tier
        if elapsed:
            enriched["elapsed"] = elapsed
        enriched.setdefault("evidence", "analyst_time_skip")
        out.append(enriched)
    return out


def _get_time_skip_gate(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(context, dict):
        return {}
    gate = context.get("_time_skip_gate")
    if not isinstance(gate, dict):
        return {}
    try:
        if int(gate.get("turn") or -1) != int(context.get("turn_count") or 0):
            return {}
    except (TypeError, ValueError):
        return {}
    return gate


def _set_time_skip_gate(context: Dict[str, Any], **fields: Any) -> None:
    gate = dict(_get_time_skip_gate(context))
    gate["turn"] = int(context.get("turn_count") or 0)
    gate.update(fields)
    context["_time_skip_gate"] = gate


def resolve_and_apply_time_skip(
    context: Dict[str, Any],
    *,
    user_input: str = "",
    narration: str = "",
    classifier_ask_fn=None,
    source_prefix: str = "inline",
    apply_commit: bool = True,
    tier_a_only: bool = False,
    analyst_affirmed: Optional[bool] = None,
    elapsed: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Regex tripwire; tier B uses analyst affirmation or analyst-skipped tier B only."""
    from engine.chrono_commit import apply_time_pressure_deltas

    _ = classifier_ask_fn
    if not isinstance(context, dict):
        return None
    from engine.session_locks import is_time_locked

    if is_time_locked(context):
        return {"committed": False, "tier": None, "reason": "time_locked"}
    if _explicit_time_skip_already_applied(context):
        marker = context.get("_explicit_time_skip_applied")
        out = dict(marker) if isinstance(marker, dict) else {}
        out["committed"] = True
        return out

    gate = _get_time_skip_gate(context)
    if gate.get("resolved"):
        result = gate.get("result")
        if isinstance(result, dict):
            return dict(result)
        est_cached = gate.get("est")
        if isinstance(est_cached, dict) and gate.get("would_commit") and apply_commit:
            marker = commit_time_skip(
                context,
                int(est_cached.get("minutes_passed") or 0),
                weekday=est_cached.get("weekday"),
                target_clock_minutes=est_cached.get("target_clock_minutes"),
                label=str(est_cached.get("label") or ""),
                source=f"{source_prefix}:{est_cached.get('source') or 'heuristic'}",
                tier=gate.get("tier"),
                elapsed=gate.get("elapsed") or elapsed,
            )
            if marker:
                result = {
                    "committed": True,
                    "tier": gate.get("tier"),
                    "regex_source": est_cached.get("source"),
                    "classifier": gate.get("classifier"),
                    **marker,
                }
                _set_time_skip_gate(context, committed=True, result=result)
                return result
        return {
            "committed": bool(gate.get("committed")),
            "tier": gate.get("tier"),
            "regex_source": (est_cached or {}).get("source") if isinstance(est_cached, dict) else None,
            "classifier": gate.get("classifier"),
            "would_commit": bool(gate.get("would_commit")),
        }

    blob = f"{user_input or ''}\n{narration or ''}".strip()
    est = _estimate_time_skip_candidate(blob, context)
    if not est:
        _set_time_skip_gate(
            context,
            resolved=True,
            committed=False,
            would_commit=False,
            result={"committed": False, "tier": None},
        )
        return None

    tier = classify_time_skip_tier(est, blob)
    est = dict(est)
    est["match_sentence"] = _trigger_sentence(blob, est)
    est["tier"] = tier

    if tier is None:
        result = {
            "committed": False,
            "would_commit": False,
            "tier": None,
            "regex_source": est.get("source"),
            "blocked": "plan_guard",
        }
        _set_time_skip_gate(
            context,
            resolved=True,
            committed=False,
            would_commit=False,
            tier=None,
            est=est,
            result=result,
            phase="inline_tier_a" if tier_a_only else "full",
        )
        return result

    classifier_info: Optional[Dict[str, Any]] = None
    would_commit = False
    if tier_a_only and tier != "A":
        would_commit = False
    elif tier in ("A", "B"):
        if analyst_affirmed is True:
            would_commit = (
                True
                if tier == "A"
                else not _tier_b_sentence_blocked(blob, est)
            )
            classifier_info = {"story_time_advanced": would_commit, "source": "analyst_extract"}
        elif analyst_affirmed is False:
            would_commit = False
            classifier_info = {"story_time_advanced": False, "source": "analyst_extract"}

    marker: Optional[Dict[str, Any]] = None
    committed = False
    if would_commit and apply_commit:
        marker = commit_time_skip(
            context,
            int(est.get("minutes_passed") or 0),
            weekday=est.get("weekday"),
            target_clock_minutes=est.get("target_clock_minutes"),
            label=str(est.get("label") or ""),
            source=f"{source_prefix}:{est.get('source') or 'heuristic'}",
            tier=tier,
            elapsed=elapsed,
        )
        committed = marker is not None

    pressure_info = apply_time_pressure_deltas(
        context,
        tier_b_match=(tier == "B"),
        analyst_ran=(analyst_affirmed is not None or bool(context.get("_analyst_extract_ran"))),
        analyst_declined_skip=(
            tier == "B"
            and (
                analyst_affirmed is False
                or (
                    bool(context.get("_analyst_extract_ran"))
                    and analyst_affirmed is not True
                    and not would_commit
                )
            )
        ),
        committed=committed,
    )

    result = {
        "committed": committed,
        "would_commit": would_commit,
        "tier": tier,
        "regex_source": est.get("source"),
        "classifier": classifier_info,
        "time_pressure": pressure_info,
    }
    if marker:
        result.update(marker)

    _set_time_skip_gate(
        context,
        resolved=True,
        committed=committed,
        would_commit=would_commit,
        tier=tier,
        est=est,
        classifier=classifier_info,
        result=result,
        phase="inline_tier_a" if tier_a_only else "full",
        elapsed=elapsed,
    )
    return result


def finalize_turn_time_pressure(
    context: Optional[Dict[str, Any]],
    *,
    user_input: str = "",
    narration: str = "",
) -> Dict[str, Any]:
    """End-of-turn pressure bump for same-band banter (no skip commit)."""
    from engine.chrono_commit import apply_time_pressure_deltas, same_band_banter_streak

    if not isinstance(context, dict):
        return {"before": 0, "after": 0, "delta": 0}
    if context.get("_explicit_time_skip_applied"):
        return apply_time_pressure_deltas(context, committed=True)
    blob = f"{user_input or ''}\n{narration or ''}".strip()
    est = _estimate_time_skip_candidate(blob, context)
    tier = classify_time_skip_tier(est, blob) if est else None
    analyst_ran = bool(context.get("_analyst_extract_ran"))
    had_skip = any(
        str(r.get("type") or "") == "time_skip"
        for r in (context.get("_last_analyst_extractions") or [])
        if isinstance(r, dict)
    )
    return apply_time_pressure_deltas(
        context,
        tier_b_match=(tier == "B"),
        analyst_ran=analyst_ran,
        analyst_declined_skip=(analyst_ran and not had_skip and tier == "B"),
        committed=False,
        same_band_streak=same_band_banter_streak(context),
    )


def prepare_time_skip_gate_for_analyst_phase(context: Optional[Dict[str, Any]]) -> None:
    """Drop inline Tier-A gate so analyst pass can evaluate narration + Tier B."""
    if not isinstance(context, dict):
        return
    gate = _get_time_skip_gate(context)
    if gate.get("phase") == "inline_tier_a" and not gate.get("committed"):
        context.pop("_time_skip_gate", None)


def time_skip_op_matches_applied(context: Optional[Dict[str, Any]], ext: Dict[str, Any]) -> bool:
    marker = (context or {}).get("_explicit_time_skip_applied")
    if not isinstance(marker, dict) or not isinstance(ext, dict):
        return False
    from engine.chrono.bands import lookup_chrono_band

    band = lookup_chrono_band(str(ext.get("band") or ""))
    if band is not None:
        return str(marker.get("band_id") or "") == band.id
    try:
        mins = int(ext.get("minutes_passed") or 0)
    except (TypeError, ValueError):
        return False
    return (
        int(marker.get("minutes_passed") or 0) == mins
        and marker.get("weekday") == ext.get("weekday")
        and marker.get("target_clock_minutes") == ext.get("target_clock_minutes")
    )


def estimate_explicit_time_skip(
    text: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Structured skip estimate with tier hint. None when no elapsed pattern."""
    blob = str(text or "").strip()
    est = _estimate_time_skip_candidate(blob, context)
    if not est:
        return None
    est = dict(est)
    est["tier"] = classify_time_skip_tier(est, blob)
    return est


def estimate_explicit_time_skip_minutes(
    text: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    """Return minutes for unambiguous elapsed skip language, or None when unclear."""
    est = estimate_explicit_time_skip(text, context)
    if not est:
        return None
    return int(est["minutes_passed"])


_CLOSED_TIME_SOURCES = frozenset({"clock_landing", "counted_span"})

_WEEKDAY_NAMES_LOWER = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)


def normalize_time_skip_change(
    change: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Band-native analyst time_skip; maps legacy elapsed buckets when band omitted."""
    row = dict(change or {})
    if not row.get("band"):
        elapsed = str(row.get("elapsed") or "").strip().lower()
        if elapsed == "overnight":
            row["band"] = "morning"
            row.setdefault("day_delta", 1)
        elif elapsed == "multi_day":
            row["band"] = "morning"
            try:
                row.setdefault("day_delta", max(1, int(row.get("day_delta") or 1)))
            except (TypeError, ValueError):
                row["day_delta"] = 1
        elif elapsed == "next_phase" and isinstance(context, dict):
            from engine.chrono.bands import CHRONO_BANDS, advance_phase, band_index_for_minutes

            ch = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
            try:
                day = max(1, int(ch.get("day") or 1))
                minutes = int(ch.get("minutes") or 0)
            except (TypeError, ValueError):
                day, minutes = 1, 0
            day, minutes = advance_phase(day, minutes)
            row["band"] = CHRONO_BANDS[band_index_for_minutes(minutes)].id
            row["day_delta"] = max(0, day - max(1, int(ch.get("day") or 1)))
        elif row.get("minutes_passed") is not None:
            return None

    from engine.chrono.bands import lookup_chrono_band

    band = lookup_chrono_band(str(row.get("band") or ""))
    if band is None:
        return None
    try:
        day_delta = max(0, int(row.get("day_delta") or 0))
    except (TypeError, ValueError):
        day_delta = 0
    weekday = str(row.get("weekday") or "").strip().lower()
    if weekday and weekday not in _WEEKDAY_NAMES_LOWER:
        weekday = ""
    try:
        confidence = float(row.get("confidence") if row.get("confidence") is not None else 1.0)
    except (TypeError, ValueError):
        confidence = 1.0
    out: Dict[str, Any] = {
        "type": "time_skip",
        "band": band.id,
        "day_delta": day_delta,
        "confidence": confidence,
    }
    if weekday:
        out["weekday"] = weekday
    ev = row.get("evidence")
    if ev is not None and str(ev).strip():
        out["evidence"] = str(ev).strip()
    if row.get("source"):
        out["source"] = str(row.get("source"))
    return out


def normalize_time_skip_extractions(
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Keep valid band-native time_skip rows; drop invalid legacy minute-only rows."""
    out: List[Dict[str, Any]] = []
    for row in extractions or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("type") or "") != "time_skip":
            out.append(row)
            continue
        norm = normalize_time_skip_change(row, context)
        if norm:
            out.append(norm)
    return out


def closed_estimate_to_time_skip_change(
    est: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Map closed-form regex estimate to band-native time_skip (fallback only)."""
    if not isinstance(est, dict):
        return None
    from engine.chrono.bands import CHRONO_BANDS, band_index_for_minutes

    source = str(est.get("source") or "")
    mins = int(est.get("minutes_passed") or 0)
    weekday = est.get("weekday")
    if source == "clock_landing":
        clock = est.get("target_clock_minutes")
        if clock is None:
            return None
        band = CHRONO_BANDS[band_index_for_minutes(int(clock))]
        row: Dict[str, Any] = {
            "type": "time_skip",
            "band": band.id,
            "day_delta": 0,
            "confidence": 0.95,
            "evidence": "explicit_time_language",
            "source": "python_heuristic",
        }
        if weekday:
            row["weekday"] = str(weekday).lower()
        return normalize_time_skip_change(row, context)
    if source == "counted_span" and mins > 0:
        if mins >= _DAY_MINUTES:
            day_delta = max(1, mins // _DAY_MINUTES)
            row = {
                "type": "time_skip",
                "band": "morning",
                "day_delta": day_delta,
                "confidence": 0.95,
                "evidence": "explicit_time_language",
                "source": "python_heuristic",
            }
            return normalize_time_skip_change(row, context)
        ch = (context or {}).get("chrono") if isinstance(context, dict) else {}
        try:
            cur = int(ch.get("minutes") or 0)
        except (TypeError, ValueError):
            cur = 0
        from engine.chrono.bands import clamp_minutes

        target = clamp_minutes(cur + mins)
        band = CHRONO_BANDS[band_index_for_minutes(target)]
        day_delta = 1 if target <= cur else 0
        row = {
            "type": "time_skip",
            "band": band.id,
            "day_delta": day_delta,
            "confidence": 0.95,
            "evidence": "explicit_time_language",
            "source": "python_heuristic",
        }
        return normalize_time_skip_change(row, context)
    return None


def maybe_inject_explicit_time_skip(
    message: str,
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
    *,
    user_input: Optional[str] = None,
    narration: Optional[str] = None,
    classifier_ask_fn=None,
    allow_closed_fallback: bool = False,
) -> List[Dict[str, Any]]:
    """Normalize model time_skip rows.

    A new row is injected only after an extractor error, and only from a
    numeric clock or a counted span on the player line.
    """
    _ = classifier_ask_fn
    rows = list(extractions or [])
    if user_input is not None or narration is not None:
        blob_user = str(user_input or "")
    else:
        turn_blob = _turn_blob_from_analyst_message(message, context)
        blob_user = turn_blob

    rows = normalize_time_skip_extractions(rows, context)
    if any(str(e.get("type") or "") == "time_skip" for e in rows if isinstance(e, dict)):
        return rows
    if not allow_closed_fallback:
        return rows

    from engine.session_locks import is_time_locked

    if not isinstance(context, dict):
        return rows
    if is_time_locked(context):
        return rows
    if _explicit_time_skip_already_applied(context):
        return rows

    est = _estimate_time_skip_candidate(blob_user, context)
    if not isinstance(est, dict):
        return rows
    if str(est.get("source") or "") not in _CLOSED_TIME_SOURCES:
        return rows
    tier = classify_time_skip_tier(est, blob_user)
    if tier is None:
        return rows
    synthetic = closed_estimate_to_time_skip_change(est, context)
    if synthetic:
        rows.append(synthetic)
    return rows


def apply_closed_form_time_fallback(
    context: Optional[Dict[str, Any]],
    user_input: str = "",
) -> Optional[Dict[str, Any]]:
    """Move the clock from a player-line numeric clock or counted span.

    Call only when the analyst errored or never ran. Phrase skips do not.
    """
    if not isinstance(context, dict):
        return None
    from engine.session_locks import is_time_locked

    if is_time_locked(context) or _explicit_time_skip_already_applied(context):
        return None
    line = str(user_input or "").strip()
    est = _estimate_time_skip_candidate(line, context)
    if not isinstance(est, dict):
        return None
    if str(est.get("source") or "") not in _CLOSED_TIME_SOURCES:
        return None
    if classify_time_skip_tier(est, line) is None:
        return None
    try:
        mins = int(est.get("minutes_passed") or 0)
    except (TypeError, ValueError):
        return None
    if mins <= 0:
        return None
    synthetic = closed_estimate_to_time_skip_change(est, context)
    if not synthetic:
        return None
    from engine.chrono.commit import commit_time_skip_from_analyst

    marker = commit_time_skip_from_analyst(context, synthetic)
    if not marker:
        return None
    return {"committed": True, "regex_source": est.get("source"), **marker}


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
    tier: Optional[str] = None,
    elapsed: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Single chrono writer for skip language and ESE ``time_skip`` (band-native)."""
    if not isinstance(context, dict):
        return None
    try:
        mins = int(minutes_passed or 0)
    except (TypeError, ValueError):
        mins = 0
    if mins <= 0 and tier != "B":
        return None
    if tier == "B" and mins <= 0:
        mins = 60
    from engine.chrono_commit import commit_chrono_advance, commit_time_skip_via_plan

    if source == "slash_pass":
        plan = {"kind": "exact_minutes", "minutes_passed": mins, "label": label}
        return commit_chrono_advance(context, plan, source=source)
    est = {
        "minutes_passed": mins,
        "weekday": weekday,
        "target_clock_minutes": target_clock_minutes,
        "label": label,
        "source": source,
    }
    return commit_time_skip_via_plan(
        context,
        est,
        tier=tier,
        elapsed=elapsed,
        source=str(source or "python_heuristic"),
    )


def commit_day_set(
    context: Dict[str, Any],
    day: int,
    *,
    label: str = "",
    source: str = "slash_day",
) -> Optional[Dict[str, Any]]:
    """Set the in-world day and mirror SQLite ``world_clock`` from live chrono."""
    if not isinstance(context, dict):
        return None
    try:
        day_n = max(1, int(day))
    except (TypeError, ValueError):
        return None
    ch = context.setdefault("chrono", {})
    ch["day"] = day_n
    from engine.memory_store import sync_world_clock_from_chrono

    sync_world_clock_from_chrono(context)
    return {
        "day": day_n,
        "turn": int(context.get("turn_count") or 0),
        "source": str(source or "slash_day"),
        "label": str(label or ""),
    }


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
    classifier_ask_fn=None,
) -> Optional[Dict[str, Any]]:
    """Prime time-skip gate only; commits flow through analyst affirmation."""
    if not isinstance(context, dict):
        return None
    result = resolve_and_apply_time_skip(
        context,
        user_input=user_input,
        narration=narration,
        classifier_ask_fn=classifier_ask_fn,
        source_prefix="inline_tier_a",
        apply_commit=False,
        tier_a_only=False,
    )
    if not result or not result.get("committed"):
        return None
    return result
