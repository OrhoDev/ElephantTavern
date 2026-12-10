"""Canonical in-world time-of-day bands (HUD + narrator fuzzy clock)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

DAY_MINUTES = 24 * 60


@dataclass(frozen=True)
class ChronoBand:
    id: str
    label: str
    start_minute: int
    anchor_minute: int


# Ordered from midnight forward. Keep in sync with frontend/src/utils/chronoBand.js
CHRONO_BAND_IDS: Tuple[str, ...] = (
    "late_night",
    "dawn",
    "morning",
    "midday",
    "afternoon",
    "dusk",
    "evening",
    "night",
)

CHRONO_BANDS: Tuple[ChronoBand, ...] = (
    ChronoBand("late_night", "Late Night", 0, 0),
    ChronoBand("dawn", "Dawn", 300, 330),
    ChronoBand("morning", "Morning", 420, 480),
    ChronoBand("midday", "Midday", 660, 720),
    ChronoBand("afternoon", "Afternoon", 840, 900),
    ChronoBand("dusk", "Dusk", 1020, 1050),
    ChronoBand("evening", "Evening", 1080, 1110),
    ChronoBand("night", "Night", 1200, 1260),
)


def clamp_minutes(minutes: int) -> int:
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        m = 0
    m = m % DAY_MINUTES
    if m < 0:
        m += DAY_MINUTES
    return max(0, min(DAY_MINUTES - 1, m))


def band_index_for_minutes(minutes: int) -> int:
    m = clamp_minutes(minutes)
    idx = 0
    for i, band in enumerate(CHRONO_BANDS):
        if m >= band.start_minute:
            idx = i
    return idx


def band_for_minutes(minutes: int) -> str:
    return CHRONO_BANDS[band_index_for_minutes(minutes)].label


# Length is only a tie-break when two phrases start on the same character.
# The opening clock picks the earliest match in the scenario text.
# Bare "night" is matched apart from this list so "night bell" is not a clock.
_OPENING_CLOCK_PHRASES: Tuple[Tuple[str, str], ...] = (
    ("late night", "late_night"),
    ("late afternoon", "afternoon"),
    ("early afternoon", "afternoon"),
    ("late morning", "morning"),
    ("early morning", "morning"),
    ("late evening", "evening"),
    ("early evening", "evening"),
    ("midday", "midday"),
    ("afternoon", "afternoon"),
    ("morning", "morning"),
    ("dawn", "dawn"),
    ("dusk", "dusk"),
    ("evening", "evening"),
)

# "night bell" is a noun. Bare "night" and "night has fallen" are the band.
_NIGHT_BAND_RE = re.compile(r"(?i)\bnight\b(?!\s+bell\b)")


def _opening_phrase_spans(text: str) -> List[Tuple[int, int, str]]:
    """``(start, end, band_id)`` for each clock phrase in ``text``."""
    spans: List[Tuple[int, int, str]] = []
    for phrase, band_id in _OPENING_CLOCK_PHRASES:
        for match in re.finditer(rf"(?i)\b{re.escape(phrase)}\b", text):
            spans.append((match.start(), match.end(), band_id))
    return spans


def _night_spans(text: str, phrases: List[Tuple[int, int, str]]) -> List[Tuple[int, int]]:
    """Bare night spans that are not the tail of a longer phrase such as late night."""
    found: List[Tuple[int, int]] = []
    for match in _NIGHT_BAND_RE.finditer(text):
        start, end = match.start(), match.end()
        inside = any(
            start >= left and end <= right and (right - left) > (end - start)
            for left, right, _band in phrases
        )
        if not inside:
            found.append((start, end))
    return found


def minutes_named_in_text(text: str) -> Optional[int]:
    """Anchor minute when ``text`` names a time of day, else None.

    The earliest phrase in the text wins. Two phrases that start on the same
    character keep the longer one. A noun like "night bell" is not a band.
    """
    raw = str(text or "")
    if not raw.strip():
        return None
    phrases = _opening_phrase_spans(raw)
    candidates: List[Tuple[int, int, str]] = [
        (start, end - start, band_id) for start, end, band_id in phrases
    ]
    candidates.extend(
        (start, end - start, "night") for start, end in _night_spans(raw, phrases)
    )
    if not candidates:
        return None
    _start, _length, band_id = min(candidates, key=lambda item: (item[0], -item[1]))
    band = lookup_chrono_band(band_id)
    if band is None:
        return None
    return band.anchor_minute


def foreign_bands_named_in_text(text: str, current_label: str) -> List[str]:
    """Band labels named in ``text`` that are not the current band."""
    current = str(current_label or "").strip().casefold()
    raw = str(text or "")
    if not raw.strip() or not current:
        return []
    found: List[str] = []
    seen: set[str] = set()
    phrases = _opening_phrase_spans(raw)
    for _phrase, band_id in _OPENING_CLOCK_PHRASES:
        if not any(hit_id == band_id for _start, _end, hit_id in phrases):
            continue
        band = lookup_chrono_band(band_id)
        if band is None or band.label.casefold() == current or band.label in seen:
            continue
        seen.add(band.label)
        found.append(band.label)
    if _night_spans(raw, phrases):
        band = lookup_chrono_band("night")
        if band is not None and band.label.casefold() != current and band.label not in seen:
            found.append(band.label)
    return found


def opening_clock_minutes(start_minutes: int, scenario: str) -> int:
    """Session open. A scenario that names the time of day wins over the default."""
    named = minutes_named_in_text(scenario)
    if named is not None:
        return named
    try:
        return int(start_minutes)
    except (TypeError, ValueError):
        return 9 * 60


def lookup_chrono_band(spec: str) -> Optional[ChronoBand]:
    """Resolve band id or label (case-insensitive) to a canonical band."""
    raw = str(spec or "").strip().lower().replace(" ", "_")
    if not raw:
        return None
    for band in CHRONO_BANDS:
        if band.id == raw:
            return band
        if band.label.lower().replace(" ", "_") == raw:
            return band
    return None


def advance_phase(day: int, minutes: int) -> Tuple[int, int]:
    """Snap to the next band anchor, or next calendar day at Morning after Night."""
    try:
        d = max(1, int(day))
    except (TypeError, ValueError):
        d = 1
    m = clamp_minutes(minutes)
    idx = band_index_for_minutes(m)
    if idx < len(CHRONO_BANDS) - 1:
        nxt = CHRONO_BANDS[idx + 1]
        return d, clamp_minutes(nxt.anchor_minute)
    morning = next(b for b in CHRONO_BANDS if b.id == "morning")
    return d + 1, clamp_minutes(morning.anchor_minute)


def band_boundaries_for_tests() -> List[Tuple[int, str]]:
    """(start_minute, label) for boundary tests shared conceptually with JS."""
    return [(b.start_minute, b.label) for b in CHRONO_BANDS]
