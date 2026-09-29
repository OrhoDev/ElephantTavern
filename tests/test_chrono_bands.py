"""Chrono band boundaries and manual phase advance."""

from __future__ import annotations

from engine.chrono_bands import (
    CHRONO_BANDS,
    advance_phase,
    band_for_minutes,
    band_index_for_minutes,
)


def test_band_boundaries_match_canonical_table():
    cases = [
        (0, "Late Night"),
        (299, "Late Night"),
        (300, "Dawn"),
        (419, "Dawn"),
        (420, "Morning"),
        (659, "Morning"),
        (660, "Midday"),
        (839, "Midday"),
        (840, "Afternoon"),
        (1019, "Afternoon"),
        (1020, "Dusk"),
        (1079, "Dusk"),
        (1080, "Evening"),
        (1199, "Evening"),
        (1200, "Night"),
        (1439, "Night"),
    ]
    for minutes, label in cases:
        assert band_for_minutes(minutes) == label, minutes


def test_advance_phase_mid_day():
    day, mins = advance_phase(3, 900)
    assert day == 3
    assert band_for_minutes(mins) == "Dusk"
    assert mins == 1050


def test_advance_phase_rolls_to_next_morning():
    day, mins = advance_phase(5, 1300)
    assert day == 6
    assert band_for_minutes(mins) == "Morning"
    assert mins == 480


def test_band_index_monotonic():
    assert band_index_for_minutes(0) == 0
    assert band_index_for_minutes(1300) == len(CHRONO_BANDS) - 1
