"""Canonical in-world time-of-day bands (HUD + narrator fuzzy clock)."""

from __future__ import annotations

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
