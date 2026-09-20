import json
import logging
import re
from typing import Any, Callable, Dict, List, Union, Literal, Optional
from pydantic import BaseModel, Field, ValidationError
from engine.analyst_attributes import (
    MAX_ATTRIBUTE_CHANGES_PER_TURN,
    cap_extractions,
    inventory_precondition_conflict,
    is_allowed_analyst_attribute,
    is_location_value_sane,
    is_mood_attribute,
    requires_validator_llm,
    snap_inventory_key,
)
from engine.context.runtime import (
    get_analyst_extractor_system_prompt,
    get_analyst_validator_system_prompt,
    get_prompt_library_section,
)
from engine.analyst_schema import (
    analyst_structured_kwargs,
    analyst_validator_structured_kwargs,
)
from engine.ese_apply import apply_ese_ops
from engine.memory_store import (
    get_entity_id_by_name,
    log_event,
    get_non_character_entities,
    resolve_entity_attributes_for_context,
    world_id_from_context,
)

def _clean_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


_PLACEHOLDER_ENTITY_NAMES = frozenset({
    "targetnpc",
    "target_npc",
    "player",
    "user",
    "npc",
    "character",
})


def _contains_placeholder_entity(*names: Any, known: Optional[frozenset] = None) -> bool:
    """True when a name is template boilerplate rather than a real entity.

    A blocklisted token is still legitimate when it is the actual name of an
    entity in this scene (a character genuinely called "Player"), so `known`
    overrides the blocklist.
    """
    for raw in names:
        token = str(raw or "").strip().lower()
        if token in _PLACEHOLDER_ENTITY_NAMES and token not in (known or frozenset()):
            return True
    return False


def _milestone_uses_template_names(content: str) -> bool:
    low = str(content or "").lower()
    if "targetnpc" in low or "target_npc" in low:
        return True
    return bool(re.search(r"\bplayer\b", low))


_TYPE_ALIASES = {
    "attribute": "attribute",
    "state": "attribute",
    "state change": "attribute",
    "state_change": "attribute",
    "status": "attribute",
    "status declaration": "attribute",
    "status_declaration": "attribute",
    "relation": "relation",
    "relationship": "relation",
    "relationship change": "relation",
    "relationship_change": "relation",
    "milestone": "milestone",
    "hard milestone": "milestone",
    "hard_milestone": "milestone",
    "event": "milestone",
    "lore_invalidate": "lore_invalidate",
    "lore invalidate": "lore_invalidate",
    "lore_mute": "lore_invalidate",
    "lore mute": "lore_invalidate",
    "vitals_delta": "vitals_delta",
    "vitals": "vitals_delta",
    "vitals delta": "vitals_delta",
    "combat_state": "combat_state",
    "combat state": "combat_state",
    "session_flag": "combat_state",
    "spawn_entity": "spawn_entity",
    "spawn entity": "spawn_entity",
    "spawn": "spawn_entity",
    "despawn_entity": "despawn_entity",
    "despawn entity": "despawn_entity",
    "despawn": "despawn_entity",
    "remove_entity": "despawn_entity",
    "time_skip": "time_skip",
    "time skip": "time_skip",
    "timeskip": "time_skip",
}


def _infer_change_type(item: dict) -> Optional[str]:
    raw_type = str(item.get("type") or "").strip().lower()
    if raw_type in _TYPE_ALIASES:
        return _TYPE_ALIASES[raw_type]
    if item.get("content") or item.get("description") or item.get("milestone"):
        return "milestone"
    if item.get("subject") or item.get("predicate") or item.get("object"):
        return "relation"
    if item.get("impact_severity") is not None or item.get("hp_delta") is not None:
        return "vitals_delta"
    if item.get("minutes_passed") is not None:
        return "time_skip"
    if item.get("combat_active") is not None:
        return "combat_state"
    if str(item.get("type") or "").strip().lower() in {"spawn_entity", "despawn_entity"}:
        return str(item.get("type") or "").strip().lower()
    if item.get("entity_id") and not item.get("attribute") and not item.get("impact_severity"):
        raw = str(item.get("type") or "").strip().lower()
        if raw in {"spawn_entity", "despawn_entity"}:
            return raw
    if item.get("entity") or item.get("entity_name") or item.get("attribute") or item.get("key"):
        return "attribute"
    return None


def _normalize_change_item(item: Any) -> Optional[dict]:
    if not isinstance(item, dict):
        return None

    norm = dict(item)
    canonical = _infer_change_type(norm)
    if not canonical:
        return None
    norm["type"] = canonical

    if canonical == "attribute":
        norm["entity"] = (
            norm.get("entity")
            or norm.get("entity_name")
            or norm.get("name")
            or norm.get("subject")
        )
        norm["attribute"] = norm.get("attribute") or norm.get("key") or norm.get("field")
        if norm.get("new_value") is None and "value" in norm:
            norm["new_value"] = norm.get("value")
        if norm.get("old_value") is None and "previous_value" in norm:
            norm["old_value"] = norm.get("previous_value")
    elif canonical == "relation":
        norm["subject"] = norm.get("subject") or norm.get("entity") or norm.get("from")
        norm["predicate"] = norm.get("predicate") or norm.get("relation") or norm.get("relationship")
        norm["object"] = norm.get("object") or norm.get("target") or norm.get("to")
    elif canonical == "milestone":
        norm["content"] = (
            norm.get("content")
            or norm.get("description")
            or norm.get("text")
            or norm.get("milestone")
        )
    elif canonical == "lore_invalidate":
        mentions = norm.get("mentions")
        if isinstance(mentions, str):
            norm["mentions"] = [mentions]
        elif mentions is None:
            norm["mentions"] = []
        entry_ids = norm.get("entry_ids")
        if isinstance(entry_ids, str):
            norm["entry_ids"] = [entry_ids]
        elif entry_ids is None:
            norm["entry_ids"] = []
        if not norm.get("mentions") and not norm.get("entry_ids"):
            content = (
                norm.get("content")
                or norm.get("description")
                or norm.get("text")
                or norm.get("reason")
            )
            if content:
                norm["mentions"] = [str(content)]
    elif canonical == "vitals_delta":
        norm["entity"] = norm.get("entity") or norm.get("entity_name") or norm.get("name")
        if norm.get("impact_severity") is None:
            norm["impact_severity"] = "none"
        try:
            norm["ce_delta"] = int(norm.get("ce_delta") or 0)
        except (TypeError, ValueError):
            norm["ce_delta"] = 0
    elif canonical == "combat_state":
        raw_active = norm.get("combat_active")
        if isinstance(raw_active, bool):
            norm["combat_active"] = raw_active
        elif isinstance(raw_active, str):
            norm["combat_active"] = raw_active.strip().lower() in {"true", "1", "yes", "active", "combat"}
        else:
            norm["combat_active"] = bool(raw_active)
    elif canonical in {"spawn_entity", "despawn_entity"}:
        norm["entity_id"] = (
            norm.get("entity_id")
            or norm.get("entity")
            or norm.get("entity_name")
            or norm.get("name")
        )
    elif canonical == "time_skip":
        mins = norm.get("minutes_passed")
        if mins is None:
            mins = norm.get("minutes")
        if mins is None and norm.get("hours") is not None:
            try:
                mins = int(float(norm.get("hours")) * 60)
            except (TypeError, ValueError):
                mins = None
        if mins is None and norm.get("days") is not None:
            try:
                mins = int(float(norm.get("days")) * 24 * 60)
            except (TypeError, ValueError):
                mins = None
        if mins is None and norm.get("weeks") is not None:
            try:
                mins = int(float(norm.get("weeks")) * 7 * 24 * 60)
            except (TypeError, ValueError):
                mins = None
        try:
            norm["minutes_passed"] = int(mins or 0)
        except (TypeError, ValueError):
            norm["minutes_passed"] = 0

    if norm.get("confidence") is None:
        norm["confidence"] = 1.0
    else:
        try:
            norm["confidence"] = float(norm["confidence"])
        except (TypeError, ValueError):
            norm["confidence"] = 1.0

    return norm


class AttributeChange(BaseModel):
    type: Literal['attribute']
    entity: str
    attribute: str
    old_value: Any = None
    new_value: Any
    confidence: float

class RelationChange(BaseModel):
    type: Literal['relation']
    subject: str
    predicate: str
    object: str
    strength: float = 0.5
    valence: str = 'neutral'
    confidence: float
    memo: Optional[str] = None

class MilestoneChange(BaseModel):
    type: Literal['milestone']
    content: str
    confidence: float


class LoreInvalidateChange(BaseModel):
    type: Literal['lore_invalidate']
    mentions: List[str] = Field(default_factory=list)
    entry_ids: List[str] = Field(default_factory=list)
    reason: Optional[str] = None
    confidence: float


class VitalsDeltaChange(BaseModel):
    type: Literal['vitals_delta']
    entity: str
    impact_severity: str = "none"
    ce_delta: int = 0
    condition_applied: Optional[str] = None
    condition_removed: Optional[str] = None
    confidence: float


class CombatStateChange(BaseModel):
    type: Literal['combat_state']
    combat_active: bool
    evidence: Optional[str] = None
    confidence: float


class SpawnEntityChange(BaseModel):
    type: Literal['spawn_entity']
    entity_id: str
    confidence: float
    evidence: Optional[str] = None


class DespawnEntityChange(BaseModel):
    type: Literal['despawn_entity']
    entity_id: str
    confidence: float
    evidence: Optional[str] = None


class TimeSkipChange(BaseModel):
    type: Literal['time_skip']
    minutes_passed: int
    confidence: float


ExtractionChange = Union[
    AttributeChange,
    RelationChange,
    MilestoneChange,
    LoreInvalidateChange,
    VitalsDeltaChange,
    CombatStateChange,
    SpawnEntityChange,
    DespawnEntityChange,
    TimeSkipChange,
]

class AnalystExtraction(BaseModel):
    changes: List[ExtractionChange] = Field(default_factory=list)


def _validate_change_item(norm: dict) -> Optional[ExtractionChange]:
    try:
        if norm.get("type") == "attribute":
            return AttributeChange.model_validate(norm)
        if norm.get("type") == "relation":
            return RelationChange.model_validate(norm)
        if norm.get("type") == "milestone":
            return MilestoneChange.model_validate(norm)
        if norm.get("type") == "vitals_delta":
            return VitalsDeltaChange.model_validate(norm)
        if norm.get("type") == "combat_state":
            return CombatStateChange.model_validate(norm)
        if norm.get("type") == "spawn_entity":
            return SpawnEntityChange.model_validate(norm)
        if norm.get("type") == "despawn_entity":
            return DespawnEntityChange.model_validate(norm)
        if norm.get("type") == "time_skip":
            return TimeSkipChange.model_validate(norm)
        if norm.get("type") == "lore_invalidate":
            return LoreInvalidateChange.model_validate(norm)
    except ValidationError:
        return None
    return None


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
    if not blob or not _ELAPSED_TIME_RE.search(blob):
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
    return dict(marker)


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


def parse_analyst_extraction(
    response: str, known_entities: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """Parse extractor JSON with alias normalization; keep valid items only.

    `known_entities` are the real names in play this turn; they exempt a name
    from the template-placeholder blocklist.

    A well-formed ``{"changes": []}`` is success (nothing durable changed), not
    a validation failure.
    """
    try:
        raw = json.loads(_clean_json(response))
    except (json.JSONDecodeError, ValueError):
        return []

    changes = raw.get("changes", []) if isinstance(raw, dict) else []
    if not isinstance(changes, list):
        return []

    known = frozenset(
        str(n).strip().lower() for n in (known_entities or []) if str(n or "").strip()
    )

    parsed: List[Dict[str, Any]] = []
    for item in changes:
        norm = _normalize_change_item(item)
        if not norm:
            continue
        if norm.get("type") == "relation" and _contains_placeholder_entity(
            norm.get("subject"), norm.get("object"), known=known
        ):
            continue
        if norm.get("type") == "attribute" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            continue
        if norm.get("type") == "vitals_delta" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            continue
        if norm.get("type") in {"spawn_entity", "despawn_entity"} and _contains_placeholder_entity(
            norm.get("entity_id"), known=known
        ):
            continue
        if norm.get("type") == "milestone" and _milestone_uses_template_names(str(norm.get("content") or "")):
            continue
        validated = _validate_change_item(norm)
        if validated is None:
            continue
        row = validated.model_dump()
        if row.get("type") == "attribute":
            attr_key = str(row.get("attribute") or "").strip()
            if not is_allowed_analyst_attribute(attr_key):
                continue
            if attr_key.startswith("location.") and not is_location_value_sane(row.get("new_value")):
                continue
        if row.get("type") == "vitals_delta":
            sev = str(row.get("impact_severity") or "none").strip().lower()
            if sev == "none" and int(row.get("ce_delta") or 0) == 0:
                ca = str(row.get("condition_applied") or "none").strip().lower()
                cr = str(row.get("condition_removed") or "none").strip().lower()
                if ca in ("none", "", "null") and cr in ("none", "", "null"):
                    continue
        parsed.append(row)
    return cap_extractions(parsed)


def _analyst_raw_claimed_changes(response: str) -> Optional[int]:
    """Return how many change objects the model claimed, or None if unparseable."""
    try:
        raw = json.loads(_clean_json(response))
    except (json.JSONDecodeError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    changes = raw.get("changes", [])
    if not isinstance(changes, list):
        return None
    return len(changes)


_LEADING_ARTICLE = re.compile(r"^(the|a|an)\s+", re.IGNORECASE)


def _entity_named_in_text(name: str, text_lower: str) -> bool:
    """Whether prose refers to an entity, tolerating articles and modifiers.

    "The Vault" must match "the heavy vault door", so the bare noun is matched
    on word boundaries rather than requiring the full display name verbatim.
    """
    candidate = _LEADING_ARTICLE.sub("", str(name or "").strip()).strip().lower()
    if len(candidate) < 3:
        return False
    return re.search(rf"\b{re.escape(candidate)}\b", text_lower) is not None


def resolve_entity(name: str, char_entities: Dict[int, str]) -> Optional[int]:
    if not name: return None
    name_lower = name.lower()
    for eid, cname in char_entities.items():
        cname_lower = cname.lower()
        if name_lower == cname_lower or name_lower in cname_lower or cname_lower in name_lower:
            return eid
    return None

def is_valid_attribute_key(key: str) -> bool:
    """Validates if a key follows the category.attribute convention."""
    return bool(re.match(r'^[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+$', str(key)))

def get_confidence_tier(confidence: float) -> str:
    """Returns the routing tier for a given confidence score."""
    if confidence >= 0.85:
        return 'auto_commit'
    elif confidence >= 0.60:
        return 'flag'
    else:
        return 'reject'

def calculate_relation_valence(trust_score: float) -> str:
    """Maps a numeric trust score [-1.0, 1.0] to a valence label."""
    if trust_score > 0.5:
        return 'friendly'
    elif trust_score < -0.5:
        return 'hostile'
    else:
        return 'neutral'


def _skip_validator_llm(ext: Dict[str, Any], dm_firewall: Optional[set], *, social_mode: bool = False) -> bool:
    """Skip per-extraction validator LLM when prose-first DM or already confident."""
    if dm_firewall is not None:
        return True
    if _physical_validator_bypass(ext):
        return True
    if requires_validator_llm(ext):
        return False
    threshold = 0.75 if social_mode else 0.88
    try:
        return float(ext.get("confidence", 0)) >= threshold
    except (TypeError, ValueError):
        return False


PLAYER_MOOD_OWNED_FLAG = "player_mood_owned"


def _extraction_targets_session_player(ext: Dict[str, Any], context: Optional[Dict[str, Any]]) -> bool:
    from engine.context.runtime import get_active_character, is_session_player

    name = str(ext.get("entity") or "").strip()
    if not name or not isinstance(context, dict):
        return False
    target = get_active_character(context, name)
    return bool(target) and is_session_player(target, context)


def _is_player_owned_mood(ext: Dict[str, Any], context: Optional[Dict[str, Any]]) -> bool:
    """True when the analyst proposed a mood write on the human player."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if not is_mood_attribute(ext.get("attribute") or ""):
        return False
    return _extraction_targets_session_player(ext, context)


def _attribute_is_restated(ext: Dict[str, Any], entity_state: Dict[str, Any]) -> bool:
    """True when new_value already matches scoped DB/RAM for this key."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    key = str(ext.get("attribute") or "").strip()
    if not key or not isinstance(entity_state, dict) or key not in entity_state:
        return False
    new_val = ext.get("new_value")
    cur = entity_state.get(key)
    if key == "location.current":
        from engine.location_context import same_location_label

        return same_location_label(cur, new_val)
    return str(cur).strip().lower() == str(new_val).strip().lower()


def _player_location_ungrounded(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    turn_text: str,
) -> bool:
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if str(ext.get("attribute") or "").strip() != "location.current":
        return False
    if not _extraction_targets_session_player(ext, context):
        return False
    from engine.location_context import player_location_extract_is_actionable

    return not player_location_extract_is_actionable(
        context,
        str(ext.get("new_value") or ""),
        turn_text,
    )


def _location_extract_is_interior(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
) -> bool:
    """True when the extract is a room/door of the current site, not a site change."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if str(ext.get("attribute") or "").strip() != "location.current":
        return False
    from engine.location_context import should_skip_location_transfer

    return should_skip_location_transfer(str(ext.get("new_value") or ""), context)


def _physical_validator_bypass(ext: Dict[str, Any]) -> bool:
    """
    Physical transitions from the extractor bypass the 8B validator.
    Trust vitals, location.current, inventory.*, and time_skip commits directly.
    """
    change_type = str(ext.get("type") or "").strip().lower()
    attribute_name = str(ext.get("attribute") or "").strip()
    if change_type == "vitals_delta":
        return True
    if change_type == "time_skip":
        return True
    if change_type in {"spawn_entity", "despawn_entity"}:
        return True
    if change_type == "attribute":
        if attribute_name == "location.current":
            return True
        if attribute_name.startswith("inventory."):
            return True
    return False


def _apply_physical_validator_bypass(ext: Dict[str, Any]) -> None:
    """Mark a physical extraction as validator-clean with extractor-trusted confidence."""
    try:
        ext["confidence"] = max(float(ext.get("confidence", 0.9) or 0), 0.9)
    except (TypeError, ValueError):
        ext["confidence"] = 0.9
    ext["validation_bypass"] = "physical"
    ext["validation_status"] = "clean"


def run_extractor(
    message: str,
    relevant_db_state: str,
    ask_fn: Callable,
    *,
    roster: Optional[List[str]] = None,
    witnesses: Optional[List[str]] = None,
    intent_plan: str = "",
    extraction_mode: str = "combat",
    world_roster: Optional[List[str]] = None,
    scene_objects: Optional[List[str]] = None,
    retry_feedback: str = "",
    extract_debug: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    system = get_analyst_extractor_system_prompt()
    
    try:
        db_data = json.loads(relevant_db_state)
        schema_info = ""
        for ent, attrs in db_data.items():
            keys = list(attrs.keys())
            if keys:
                schema_info += f"- {ent} existing keys: {', '.join(keys)}\n"
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        schema_info = "No existing schema keys provided."

    roster_line = ""
    if roster:
        roster_line = (
            f"\nSCENE ROSTER (in-scene — attribute, vitals, relation changes): {', '.join(roster)}.\n"
            "Do NOT copy names from this prompt template. Do NOT invent characters not in the message.\n"
        )

    world_line = ""
    if world_roster:
        world_line = (
            f"\nWORLD ROSTER (spawnable off-screen characters): {', '.join(world_roster)}.\n"
            "Use spawn_entity ONLY for world-roster IDs when prose shows physical arrival into the scene.\n"
            "Use despawn_entity when a character physically leaves the scene (exits, walks away, dismissed).\n"
            "spawn_entity / despawn_entity may reference world-roster IDs NOT in the scene roster.\n"
        )

    object_line = ""
    if scene_objects:
        object_line = (
            f"\nSCENE OBJECTS: {', '.join(scene_objects)}. "
            "Extract status.condition when prose alters them (in addition to character changes).\n"
        )

    witness_line = ""
    if witnesses:
        witness_line = (
            f"\n<active_witnesses>{', '.join(witnesses)}</active_witnesses>\n"
            "Attribute/knowledge/vitals/relation subjects must be witnesses. "
            "Do not update off-screen internals.\n"
        )

    intent_block = ""
    if (intent_plan or "").strip():
        intent_block = f"\nIntent plan (validate prose against this):\n{intent_plan.strip()}\n"

    retry_block = ""
    if (retry_feedback or "").strip():
        retry_block = (
            "\nCORRECTIVE RETRY — prior extract rejected. Fix contradicted items; do not repeat bad deltas.\n"
            f"{retry_feedback.strip()}\n"
        )

    mode = str(extraction_mode or "combat").strip().lower()
    social_turn = mode == "social"

    # Compact type list — Python allowlists/normalize are authoritative.
    type_lines = [
        'spawn_entity / despawn_entity (world-roster physical enter/leave; not rumor/phone)',
        'combat_state (combat_active true on contact fight; false on clear stand-down; max 1)',
        'attribute (allowlisted keys only; max '
        f'{MAX_ATTRIBUTE_CHANGES_PER_TURN})',
        'relation (named social edge; prefer over mood-only for trust/betrayal/hatred)',
        'milestone / lore_invalidate (irreversible story or world retire)',
        'time_skip (when player or narration advances significant time: sleep, travel, '
        '"spend the week/day", "until Saturday", "hours/days later"; emit minutes_passed as total minutes — '
        "1 hour=60, 1 day=1440, 1 week=10080; omit for ordinary turn pacing)",
    ]
    if not social_turn:
        type_lines.insert(
            0,
            'vitals_delta (HP/CE/conditions when prose is clear; max 2; skip threats/misses)',
        )
    elif social_turn:
        type_lines.insert(
            0,
            'vitals_delta (only if prose shows actual contact damage this turn — rare)',
        )

    attr_keys = (
        "status.mood|emotional_state, status.condition, status.form, location.current, "
        "inventory.<item_id> bool, knowledge.<topic>, technique.<id>.level"
    )

    if social_turn:
        mood_rule = get_prompt_library_section(
            "analyst_mood_social",
            default=(
                "MOOD: Emit status.mood / emotional_state ONLY for NPCs on a clear emotional beat. "
                "Never write the player character's mood — they own that in their own lines. "
                "Still extract player inventory, location, vitals, and mechanical conditions."
            ),
        )
        example_changes = """[
    {"type": "attribute", "entity": "NPC", "attribute": "status.mood", "old_value": "calm", "new_value": "irritated", "confidence": 0.85},
    {"type": "relation", "subject": "NPC", "predicate": "hostile_toward", "object": "PC", "strength": 0.55, "valence": "negative", "confidence": 0.8}
  ]"""
        example_note = (
            "Shape example is a CLEAR but mild beat (irritation + soft hostility). "
            "Quiet/banter turns should return {\"changes\":[]} instead. "
            "Use furious/devastated only when prose shows open rage, violence, or betrayal."
        )
    else:
        mood_rule = get_prompt_library_section(
            "analyst_mood_combat",
            default=(
                "MOOD: NPC status.mood only when prose shows a clear emotional shift — not "
                "routine combat focus or micro-tells. Never write the player character's mood."
            ),
        )
        example_changes = """[
    {"type": "combat_state", "combat_active": true, "evidence": "blow landed", "confidence": 0.9},
    {"type": "vitals_delta", "entity": "NPC", "impact_severity": "medium", "ce_delta": -15, "condition_applied": "none", "condition_removed": "none", "confidence": 0.9},
    {"type": "attribute", "entity": "NPC", "attribute": "inventory.item_id", "old_value": true, "new_value": false, "confidence": 0.9}
  ]"""
        example_note = "Shape example (replace NPC/PC with real roster names):"

    location_rule = (
        "LOCATION CHANGES: Macro-scale only. Extract `location.current` when someone "
        "changes site (a building, street, diner, park, another town). Do not extract "
        "a room, door, booth, bathroom, hallway, or kitchen inside the current place — "
        "those stay at the parent site. Do not extract a signpost, lamppost, or "
        "anything they pass on the way — wait for the destination. Prefer an authored "
        "catalog name when it matches. "
        "Do not invent famous landmarks that contradict the world. Place labels are not catalog ids."
    )

    prompt = f"""Extract durable world-state deltas. Return ONLY {{"changes":[...]}}.
Python allowlists discard invalid keys, item ids, and character names — do not invent those.
Everyday places (diner, street) are valid location.current values even when absent from Known Schema. Rooms, doors, and on-the-way landmarks of the current site are not.

TYPES (lowercase "type" on every change):
- """ + "\n- ".join(type_lines) + f"""

ATTRIBUTE KEYS: {attr_keys}
Reuse Known Schema keys verbatim. Skip micro-narration (posture/eyes/grip). Prefer 0-2 attrs on banter.
{mood_rule}
{location_rule}
Use roster/message names only — never TargetNPC, Player, or template placeholders.
Empty turn -> {{"changes": []}}.
{roster_line}{world_line}{object_line}{witness_line}
Known Schema:
{schema_info}
{intent_block}{retry_block}
Message: {message}

{example_note}
{{
  "changes": {example_changes}
}}"""

    response, _, _, _ = ask_fn(
        prompt,
        system,
        temperature=0.2,
        max_tokens=512,
        **analyst_structured_kwargs(),
    )
    known_entities = [
        *(roster or []),
        *(world_roster or []),
        *(witnesses or []),
        *(scene_objects or []),
    ]
    try:
        known_entities.extend(json.loads(relevant_db_state).keys())
    except (json.JSONDecodeError, ValueError, AttributeError, TypeError):
        pass
    parsed = parse_analyst_extraction(response, known_entities=known_entities)
    claimed = _analyst_raw_claimed_changes(response)
    if parsed:
        parse_kind = "ok"
    elif claimed is None:
        parse_kind = "invalid_json"
    elif claimed == 0:
        parse_kind = "empty"
    else:
        parse_kind = "rejected"
    if extract_debug is not None:
        extract_debug["parse"] = parse_kind
        extract_debug["claimed"] = claimed
    if not parsed:
        if parse_kind == "invalid_json":
            logging.getLogger(__name__).warning(
                "Extraction validation failed: analyst response was not valid JSON"
            )
        elif parse_kind == "rejected":
            logging.getLogger(__name__).warning(
                "Extraction validation failed: %d proposed change(s) rejected after normalization",
                claimed,
            )
        # empty → intentional {"changes": []}; stay quiet
    return parsed


def run_bulk_validator_detailed(
    indexed_extractions: List[tuple[int, Dict[str, Any]]],
    current_db_state: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[int, Dict[str, str]]:
    """Validate many extractions in one LLM call. Returns {index: {status, reason}}."""
    if not indexed_extractions:
        return {}

    payload = [{"id": idx, "extraction": ext} for idx, ext in indexed_extractions]
    system = get_analyst_validator_system_prompt()
    prompt = f"""Evaluate each extraction against the narrative and ground truth.

Ground Truth: {json.dumps(current_db_state)}

Extractions (use each object's "id" as the index in your response):
{json.dumps(payload, indent=2)}

Rules for CLEAN (valid transition):
1. Narrative describes an action that causes the change (pick up, move, damage, social shift).
2. NULL/False → True (acquisition) or True → False (loss) when the message supports it.
3. Redundant match with ground truth is CLEAN.
4. Mood labels must match prose severity (slight → irritated/uneasy; clear conflict → angry/upset;
   furious/devastated only for open rage, violence, or betrayal).

Rules for CONTRADICTION:
1. Physical impossibility (two places at once).
2. Uses a unique item not possessed and not acquired this turn.
3. Denies a hard DB fact without narrative cause.
4. Mood jumps more than one intensity step from ground truth without matching extreme prose.

Rules for RELATION extractions: subject, predicate, and object must be supported by the message.

Return JSON ONLY:
{{"validations": [{{"id": 0, "status": "clean|contradiction|ambiguous", "reason": "brief"}}]}}
"""

    max_tokens = min(768, 96 + 48 * len(indexed_extractions))
    response, _, _, _ = ask_fn(
        prompt,
        system,
        temperature=0.1,
        max_tokens=max_tokens,
        **analyst_validator_structured_kwargs(),
    )
    try:
        data = json.loads(_clean_json(response))
        raw_list = data.get("validations") or data.get("results") or []
        out: Dict[int, Dict[str, str]] = {}
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            idx = item.get("id")
            if idx is None:
                continue
            status = str(item.get("status") or "ambiguous").strip().lower()
            if status not in {"clean", "contradiction", "ambiguous", "error"}:
                status = "ambiguous"
            reason = str(item.get("reason") or "").strip()[:240]
            out[int(idx)] = {"status": status, "reason": reason}
        return out
    except (json.JSONDecodeError, TypeError, ValueError):
        # Fail closed. Mapping this to "ambiguous" used to commit at ≥ 0.60.
        return {
            idx: {"status": "error", "reason": "invalid_json"}
            for idx, _ in indexed_extractions
        }


def run_bulk_validator(
    indexed_extractions: List[tuple[int, Dict[str, Any]]],
    current_db_state: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[int, str]:
    """Validate many extractions in one LLM call. Returns {index: status}."""
    detailed = run_bulk_validator_detailed(indexed_extractions, current_db_state, ask_fn)
    return {idx: str(row.get("status") or "ambiguous") for idx, row in detailed.items()}


def _spawn_is_scheduled(world_key: str, display: str, context: Dict[str, Any]) -> bool:
    """Analyst may confirm occupancy/player summons, not invent arrivals."""
    allowed = context.get("_turn_allowed_spawns") or []
    needles = {
        str(world_key or "").strip().lower(),
        str(display or "").strip().lower(),
    }
    needles.discard("")
    for raw in allowed:
        token = str(raw or "").strip().lower()
        if token and token in needles:
            return True
    return False


def _build_dm_firewall(context: Dict[str, Any]) -> Optional[set]:
    """
    Character DM mode: only the target NPC + the player are allowed as tracked
    entities. Returns a lowercased name allowlist, or None if firewall is off.
    """
    if str(context.get("chat_mode") or "").lower() != "character_dm":
        return None
    allowed: set = set()
    target = str(context.get("target_character_name") or "").strip().lower()
    if target:
        allowed.add(target)
    target_id = str(context.get("target_character_id") or "").strip().lower()
    if target_id:
        allowed.add(target_id)
    label = str(context.get("user_character_label") or "").strip().lower()
    if label:
        allowed.add(label)
    user_id = str(context.get("user_character") or "").strip().lower()
    if user_id:
        allowed.add(user_id)
    allowed.add("you")
    for c in context.get("characters") or []:
        if not isinstance(c, dict):
            continue
        nm = str(c.get("name") or "").strip().lower()
        if nm:
            allowed.add(nm)
    return allowed


def _firewall_blocks(name: str, allowed: Optional[set]) -> bool:
    if allowed is None:
        return False
    n = str(name or "").strip().lower()
    if not n:
        return True
    if n in allowed:
        return False
    # Permit substring match for honorific-style names ("the player", "Maki Zenin").
    for ok in allowed:
        if ok and (n in ok or ok in n):
            return False
    return True


def _milestone_outside_dm_roster(content: str, dm_firewall: Optional[set]) -> bool:
    if dm_firewall is None:
        return False
    import re

    for token in re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?", str(content or "")):
        if _firewall_blocks(token, dm_firewall):
            return True
    return False


def execute_analyst_pipeline(
    message: str,
    context: Dict[str, Any],
    ask_fn: Callable,
    *,
    classifier_ask_fn: Optional[Callable] = None,
    persist_changes: bool = True,
    intent_plan: str = "",
    turn_events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run extract → validate → commit. persist_changes=False skips DB writes."""
    from engine.memory_store import resolve_memory_event_id
    from engine.witness_utils import filter_extractions_by_witnesses, witnesses_from_context

    validator_fn = classifier_ask_fn if classifier_ask_fn is not None else ask_fn

    session_id = resolve_memory_event_id(context)
    turn_number = context.get("turn_count", 0)
    dm_firewall = _build_dm_firewall(context)
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = "isolated"

    scene = context.get("scene", "")
    chars = [c["name"] for c in context.get("characters", [])]
    turn_witnesses = witnesses_from_context(context)
    context["_turn_witnesses"] = turn_witnesses

    db_state = {}
    char_entities = {}
    for c in chars:
        eid = get_entity_id_by_name(c, world_id=world_id)
        if eid:
            char_entities[eid] = c
    if scene and dm_firewall is None:
        sid = get_entity_id_by_name(scene, world_id=world_id)
        if sid:
            char_entities[sid] = scene

    # Places and objects can hold state too, but only when the prose names
    # them this turn — never via a global name scan.
    scene_object_entities: Dict[int, str] = {}
    if dm_firewall is None:
        message_lower = str(message or "").lower()
        for obj_name, obj_id in get_non_character_entities(world_id=world_id).items():
            if obj_id in char_entities:
                continue
            if _entity_named_in_text(str(obj_name), message_lower):
                scene_object_entities[obj_id] = obj_name
    target_entities: Dict[int, str] = {**char_entities, **scene_object_entities}

    world_roster: List[str] = []
    sm = context.get("state_manager")
    if sm is not None:
        scene_keys: set[str] = set()
        for c in context.get("characters") or []:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("character_id") or "").strip().lower()
            if cid:
                scene_keys.add(cid)
            name = str(c.get("name") or "").strip().lower()
            if name:
                scene_keys.add(name)
        for key in getattr(sm, "characters", {}) or {}:
            key_s = str(key).strip()
            if not key_s:
                continue
            if key_s.lower() in scene_keys:
                continue
            world_roster.append(key_s)
        world_roster.sort(key=str.lower)

    if target_entities:
        bulk_attrs = resolve_entity_attributes_for_context(list(target_entities.keys()), context)
        for eid, name in target_entities.items():
            db_state[name] = bulk_attrs.get(eid, {})

    scene_objects = sorted(scene_object_entities.values(), key=str.lower)

    extract_debug: Dict[str, Any] = {}
    try:
        extractions = run_extractor(
            message,
            json.dumps(db_state),
            ask_fn,
            roster=chars,
            witnesses=turn_witnesses,
            intent_plan=intent_plan,
            extraction_mode=str(context.get("_dpr_mode") or "combat").strip().lower(),
            world_roster=world_roster,
            scene_objects=scene_objects,
            extract_debug=extract_debug,
        )
    except Exception as ex:
        print(f"[analyst] extractor failed: {ex}")
        extractions = []
        extract_debug["parse"] = "error"
    extractions = filter_extractions_by_witnesses(
        extractions, turn_witnesses, exempt_entities=scene_objects
    )
    extractions = maybe_inject_explicit_time_skip(message, extractions, context)

    # Keep at most one combat_state; prefer highest confidence.
    combat_states = [e for e in extractions if e.get("type") == "combat_state"]
    if len(combat_states) > 1:
        combat_states.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = combat_states[0]
        extractions = [e for e in extractions if e.get("type") != "combat_state"]
        extractions.insert(0, keep)

    classification = {
        "state_relevant": bool(extractions),
        "confidence": 1.0 if extractions else 0.95,
        "categories": [],
        "source": "extractor",
    }

    if not extractions:
        if extract_debug.get("parse") == "invalid_json":
            return {
                "status": "error",
                "reason": "invalid_json",
                "classification": classification,
            }
        return {
            "status": "skipped",
            "reason": "Extractor returned no durable changes.",
            "classification": classification,
        }

    from engine.context import get_active_character
    from engine.scene_roster import (
        is_entity_in_active_scene,
        resolve_world_entity_key,
    )

    results = []
    vitals_applied: Dict[str, set] = {}

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"
    te = context.get("token_economy") if isinstance(context.get("token_economy"), dict) else {}

    def _dedupe_combat_state(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cs = [e for e in rows if e.get("type") == "combat_state"]
        if len(cs) <= 1:
            return rows
        cs.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = cs[0]
        out = [e for e in rows if e.get("type") != "combat_state"]
        out.insert(0, keep)
        return out

    def _build_validation_targets(rows: List[Dict[str, Any]]):
        bypassed: set[int] = set()
        targets: List[tuple[int, Dict[str, Any]]] = []
        for idx, ext in enumerate(rows):
            ext_type = ext.get("type", "attribute")
            if ext_type in {"milestone", "lore_invalidate", "combat_state", "spawn_entity", "despawn_entity"}:
                continue
            if _is_player_owned_mood(ext, context):
                rows[idx]["flag"] = PLAYER_MOOD_OWNED_FLAG
                continue
            if _physical_validator_bypass(ext):
                bypassed.add(idx)
                _apply_physical_validator_bypass(rows[idx])
                continue
            if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
                continue
            targets.append((idx, ext))
        return bypassed, targets

    bypassed_indices, validation_targets = _build_validation_targets(extractions)
    validation_detailed = (
        run_bulk_validator_detailed(validation_targets, db_state, validator_fn)
        if validation_targets
        else {}
    )
    validation_map = {
        idx: str(row.get("status") or "ambiguous") for idx, row in validation_detailed.items()
    }

    max_retries = int(te.get("analyst_validate_max_retries") or 1) if te.get("analyst_validate_retry") else 0
    max_retries = max(0, min(max_retries, 3))
    validate_retry_info: Dict[str, Any] = {"attempted": False, "retry_count": 0}
    
    retry_count = 0
    accumulated_feedback = []
    
    while retry_count < max_retries and validation_targets:
        contradicted = [
            (idx, ext, validation_detailed.get(idx) or {})
            for idx, ext in validation_targets
            if str((validation_detailed.get(idx) or {}).get("status") or "") == "contradiction"
        ]
        if not contradicted:
            break
            
        retry_count += 1
        validate_retry_info["attempted"] = True
        if "first_contradiction_count" not in validate_retry_info:
            validate_retry_info["first_contradiction_count"] = len(contradicted)
            validate_retry_info["triggered_by"] = ["contradiction"]
            
        feedback_lines = [f"Attempt {retry_count} failures:"]
        for idx, ext, detail in contradicted[:8]:
            reason = str(detail.get("reason") or "").strip() or "contradiction"
            feedback_lines.append(
                f"- type={ext.get('type')} entity={ext.get('entity') or ext.get('subject') or '?'}: {reason}"
            )
        accumulated_feedback.extend(feedback_lines)
        
        retry_feedback = "Rejected extractions (do not repeat these):\n" + "\n".join(accumulated_feedback)
        
        extractions = run_extractor(
            message,
            json.dumps(db_state),
            ask_fn,
            roster=chars,
            witnesses=turn_witnesses,
            intent_plan=intent_plan,
            extraction_mode=str(context.get("_dpr_mode") or "combat").strip().lower(),
            world_roster=world_roster,
            scene_objects=scene_objects,
            retry_feedback=retry_feedback,
        )
        extractions = filter_extractions_by_witnesses(
            extractions, turn_witnesses, exempt_entities=scene_objects
        )
        extractions = _dedupe_combat_state(extractions)
        
        if not extractions:
            validate_retry_info["final_validated_count"] = 0
            validate_retry_info["empty_after_retry"] = True
            break
            
        classification["state_relevant"] = True
        bypassed_indices, validation_targets = _build_validation_targets(extractions)
        validation_detailed = (
            run_bulk_validator_detailed(validation_targets, db_state, validator_fn)
            if validation_targets
            else {}
        )
        validation_map = {
            idx: str(row.get("status") or "ambiguous")
            for idx, row in validation_detailed.items()
        }
        
    if validate_retry_info["attempted"]:
        validate_retry_info["retry_count"] = retry_count
        if not validate_retry_info.get("empty_after_retry"):
            validate_retry_info["final_validated_count"] = len(validation_targets)
        else:
            return {
                "status": "skipped",
                "reason": "Extractor returned no durable changes after validate retry.",
                "classification": {
                    "state_relevant": False,
                    "confidence": 0.95,
                    "categories": [],
                    "source": "extractor",
                },
                "validate_retry": validate_retry_info,
            }

    default_validation = "ambiguous"

    def validation_status_for(idx: int, ext: Dict[str, Any]) -> str:
        if idx in bypassed_indices or _physical_validator_bypass(ext):
            return "clean"
        if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
            return "clean"
        return validation_map.get(idx, default_validation)

    def validate_extraction(ext, idx: int):
        ext_type = ext.get("type", "attribute")
        confidence = ext.get("confidence", 1.0)

        if ext.get("flag") == "witness_blocked":
            ext["committed"] = False
            results.append(ext)
            return None

        if ext.get("flag") == PLAYER_MOOD_OWNED_FLAG or _is_player_owned_mood(ext, context):
            ext["committed"] = False
            ext["flag"] = PLAYER_MOOD_OWNED_FLAG
            results.append(ext)
            return None

        if ext_type == "combat_state":
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "spawn_entity":
            entity_ref = str(ext.get("entity_id") or "").strip()
            if not entity_ref:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            world_key = resolve_world_entity_key(entity_ref, context)
            if not world_key:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_world"
                results.append(ext)
                return None
            sm_char = context.get("state_manager")
            display = entity_ref
            if sm_char is not None:
                data = sm_char.get_character(world_key)
                if isinstance(data, dict):
                    display = str(data.get("name") or world_key)
            if dm_firewall is not None and _firewall_blocks(display, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            if is_entity_in_active_scene(world_key, context):
                ext["committed"] = False
                ext["flag"] = "already_in_scene"
                results.append(ext)
                return None
            if not _spawn_is_scheduled(world_key, display, context):
                ext["committed"] = False
                ext["flag"] = "spawn_not_scheduled"
                results.append(ext)
                return None
            ext["entity_id"] = world_key
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "despawn_entity":
            entity_ref = str(ext.get("entity_id") or "").strip()
            if not entity_ref:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            world_key = resolve_world_entity_key(entity_ref, context)
            target_char = None
            if world_key:
                sm_char = context.get("state_manager")
                if sm_char is not None:
                    data = sm_char.get_character(world_key)
                    if isinstance(data, dict):
                        target_char = get_active_character(
                            context, str(data.get("name") or world_key)
                        )
            if target_char is None:
                target_char = get_active_character(context, entity_ref)
            if target_char is None:
                ext["committed"] = False
                ext["flag"] = "not_in_scene"
                results.append(ext)
                return None
            from engine.context import is_session_player

            if is_session_player(target_char, context):
                ext["committed"] = False
                ext["flag"] = "protected_player"
                results.append(ext)
                return None
            display = str(target_char.get("name") or entity_ref)
            if dm_firewall is not None and _firewall_blocks(display, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            ext["entity_id"] = world_key or entity_ref
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "milestone":
            content = ext.get("content")
            if not content: return None
            if dm_firewall is not None and _milestone_outside_dm_roster(content, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            if confidence >= 0.60:
                ext["committed"] = True
                if not persist_changes:
                    ext["flag"] = "sandbox_only"
                results.append(ext)
            return None

        if ext_type == "lore_invalidate":
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            mentions = ext.get("mentions") or []
            entry_ids = [str(x).strip() for x in (ext.get("entry_ids") or []) if str(x).strip()]
            sm = context.get("state_manager")
            nce = getattr(sm, "nce", None) if sm is not None else None
            if not entry_ids and nce is not None:
                from engine.nce.session_overrides import apply_lore_mutes, resolve_lore_mentions

                entry_ids = resolve_lore_mentions(nce, mentions)
            reason = str(ext.get("reason") or ext.get("content") or "").strip()
            if not reason and mentions:
                reason = "; ".join(str(m) for m in mentions if str(m).strip())
            if entry_ids and persist_changes:
                from engine.nce.session_overrides import apply_lore_mutes

                applied = apply_lore_mutes(
                    context,
                    entry_ids,
                    int(turn_number or 0),
                    reason=reason or "lore_invalidate",
                    source="analyst",
                )
                ext["muted_entry_ids"] = applied
                ext["committed"] = True
                if session_id:
                    log_event(
                        session_id=session_id,
                        turn_number=turn_number,
                        event_type="lore_invalidate",
                        content=reason or f"Muted NCE entries: {', '.join(applied)}",
                        is_milestone=True,
                        witnesses=turn_witnesses,
                    )
            elif entry_ids:
                ext["muted_entry_ids"] = entry_ids
                ext["committed"] = False
                ext["flag"] = "sandbox_only"
            else:
                ext["committed"] = False
                ext["flag"] = "no_matching_lore"
            results.append(ext)
            return None

        if ext_type == "relation":
            subject_name = ext.get("subject")
            predicate = ext.get("predicate")
            object_name = ext.get("object")
            
            if not subject_name or not predicate or not object_name:
                return None
                
            # Scene roster only (no global name lookup; prevents cross-entity mutation).
            subj_id = resolve_entity(subject_name, char_entities)
            obj_id = resolve_entity(object_name, char_entities)

            if dm_firewall is not None and (
                _firewall_blocks(subject_name, dm_firewall)
                or _firewall_blocks(object_name, dm_firewall)
            ):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if not subj_id or not obj_id:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            validation_status = validation_status_for(idx, ext)
            ext["validation_status"] = validation_status

            if validation_status != "clean":
                ext["committed"] = False
                ext["flag"] = validation_status or "ambiguous"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            ext["_subject_id"] = subj_id
            ext["_object_id"] = obj_id
            ext["committed"] = True
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            
            results.append(ext)
            return None

        if ext_type == "vitals_delta":
            entity_name = ext.get("entity")
            if not entity_name:
                return None

            if dm_firewall is not None and _firewall_blocks(entity_name, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            target_char = get_active_character(context, entity_name)
            if not target_char:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "time_skip":
            try:
                mins = int(ext.get("minutes_passed") or 0)
            except (TypeError, ValueError):
                mins = 0
            if mins <= 0:
                ext["committed"] = False
                ext["flag"] = "invalid_time_skip"
                results.append(ext)
                return None
            if _explicit_time_skip_already_applied(context):
                # Live turn already advanced the clock; keep extract for ledger notes only.
                ext["committed"] = False
                ext["flag"] = "already_applied_inline"
                results.append(ext)
                return None
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            # Clock advances are mechanical — trust extractor minutes when clear.
            ext["minutes_passed"] = mins
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "attribute":
            entity_name = ext.get("entity")
            attribute = ext.get("attribute")
            new_val = ext.get("new_value")
            
            if not entity_name or not attribute:
                return None

            entity_state = db_state.get(str(entity_name)) or {}
            snapped = snap_inventory_key(str(attribute), entity_state.keys())
            if snapped != attribute:
                ext["attribute_as_extracted"] = attribute
                ext["attribute"] = snapped
                attribute = snapped

            conflict = inventory_precondition_conflict(
                str(attribute), ext.get("old_value"), entity_state.get(attribute), new_val
            )
            if conflict:
                ext["committed"] = False
                ext["flag"] = "contradiction"
                ext["validation_status"] = "contradiction"
                ext["contradiction_reason"] = conflict
                results.append(ext)
                return None

            if not is_allowed_analyst_attribute(attribute):
                ext["committed"] = False
                ext["flag"] = "disallowed_key"
                results.append(ext)
                return None

            if str(attribute).startswith("location.") and not is_location_value_sane(new_val):
                ext["committed"] = False
                ext["flag"] = "invalid_location"
                results.append(ext)
                return None

            if _attribute_is_restated(ext, entity_state):
                ext["committed"] = False
                ext["flag"] = "attr_restated"
                results.append(ext)
                return None

            if _location_extract_is_interior(ext, context):
                ext["committed"] = False
                ext["flag"] = "location_interior"
                results.append(ext)
                return None

            if _player_location_ungrounded(ext, context, message):
                ext["committed"] = False
                ext["flag"] = "location_not_in_turn"
                results.append(ext)
                return None

            # Scene-scoped resolution only. Includes places/objects the message
            # named this turn; no global name fallback.
            eid = resolve_entity(entity_name, target_entities)

            if dm_firewall is not None and _firewall_blocks(entity_name, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if not eid:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            validation_status = validation_status_for(idx, ext)
            ext["validation_status"] = validation_status

            if validation_status != "clean":
                ext["committed"] = False
                ext["flag"] = validation_status or "ambiguous"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            ext["_entity_id"] = eid
            ext["committed"] = True
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            if not persist_changes:
                ext["flag"] = "sandbox_only"
                
            results.append(ext)

    for idx, ext in enumerate(extractions):
        validate_extraction(ext, idx)

    committed_ops = [ext for ext in results if ext.get("committed")]
    ese_out = apply_ese_ops(
        committed_ops,
        context,
        turn_events=turn_events,
        session_id=session_id if persist_changes else None,
        turn_number=turn_number,
        persist_changes=persist_changes,
        char_entities=char_entities,
        turn_witnesses=turn_witnesses,
        social_mode=social_mode,
    )
    for ent, kinds in (ese_out.get("vitals_applied") or {}).items():
        vitals_applied.setdefault(str(ent).strip().lower(), set()).update(kinds)

    return {
        "status": "success",
        "extractions": results,
        "persist_changes": bool(persist_changes),
        "classification": classification,
        "ese_ledger": ese_out,
        "vitals_applied": {k: sorted(v) for k, v in vitals_applied.items()},
        "validation_bypass": {
            "physical_count": len(bypassed_indices),
            "validator_called": bool(validation_targets),
            "validated_count": len(validation_targets),
            "validator_parse": (
                "invalid_json"
                if validation_targets
                and all(
                    str(validation_map.get(idx) or "") == "error"
                    for idx, _ in validation_targets
                )
                else "ok"
            ),
        },
        "validate_retry": validate_retry_info,
    }