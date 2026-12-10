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


def test_late_afternoon_opens_on_the_afternoon_band():
    from engine.chrono.bands import minutes_named_in_text, opening_clock_minutes

    named = minutes_named_in_text(
        "Late afternoon at the Crossing Gate. Ren Carver is closing the brass scale."
    )
    assert named == 900
    assert band_for_minutes(named) == "Afternoon"
    assert minutes_named_in_text("The night bell hasn't rung yet.") is None
    assert opening_clock_minutes(9 * 60, "Ash drifts over the crossing.") == 9 * 60
    assert opening_clock_minutes(9 * 60, "Late afternoon at the gate.") == 900


def test_opening_clock_follows_reading_order():
    from engine.chrono.bands import minutes_named_in_text, opening_clock_minutes

    evening = minutes_named_in_text("It is evening. The morning shift is over.")
    assert evening == 1110
    assert band_for_minutes(evening) == "Evening"
    assert opening_clock_minutes(9 * 60, "It is evening. The morning shift is over.") == 1110

    assert minutes_named_in_text("It is night.") == 1260
    assert minutes_named_in_text("Night has fallen over the gate.") == 1260
    assert band_for_minutes(1260) == "Night"
    assert opening_clock_minutes(9 * 60, "It is night.") == 1260
    assert opening_clock_minutes(9 * 60, "Night has fallen over the gate.") == 1260

    # "Good morning" is earlier in the text than "it is night", so Morning wins.
    morning = minutes_named_in_text("Good morning. It is night at the gate.")
    assert morning == 480
    assert band_for_minutes(morning) == "Morning"
    assert minutes_named_in_text("Late night at the gate.") == 0
    assert band_for_minutes(0) == "Late Night"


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
