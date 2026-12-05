"""Band-native chrono commit plans and time_pressure."""

from __future__ import annotations

from engine.chrono_bands import band_for_minutes, band_index_for_minutes
from engine.chrono_commit import (
    TIME_PRESSURE_HEURISTIC_MIN,
    commit_chrono_advance,
    commit_time_skip_via_plan,
    get_time_pressure,
    resolve_chrono_advance_plan,
)


def _ctx(**chrono_overrides):
    ch = {
        "enabled": True,
        "day": 1,
        "minutes": 9 * 60,
        "start_weekday": 0,
        "time_pressure": 0,
    }
    ch.update(chrono_overrides)
    return {"turn_count": 2, "chrono": ch}


def test_tier_b_next_phase_advances_one_band():
    ctx = _ctx()
    est = {"minutes_passed": 3 * 24 * 60, "source": "counted_span", "label": "3 days"}
    plan = resolve_chrono_advance_plan(ctx, est, tier="B", elapsed="next_phase")
    assert plan and plan.get("kind") == "phase_step"
    marker = commit_chrono_advance(ctx, plan, source="test")
    assert marker
    assert ctx["chrono"]["day"] == 1
    assert band_for_minutes(ctx["chrono"]["minutes"]) == "Midday"
    assert get_time_pressure(ctx) == 0


def test_tier_b_overnight_lands_next_morning():
    ctx = _ctx(minutes=19 * 60)
    est = {"minutes_passed": 10 * 60, "source": "next_morning", "label": "overnight"}
    plan = resolve_chrono_advance_plan(ctx, est, tier="B", elapsed="overnight")
    assert plan and plan.get("kind") == "land_morning"
    commit_chrono_advance(ctx, plan, source="test")
    assert ctx["chrono"]["day"] == 2
    assert band_for_minutes(ctx["chrono"]["minutes"]) == "Morning"


def test_tier_a_spend_week_adds_days():
    ctx = _ctx()
    est = {"minutes_passed": 7 * 24 * 60, "source": "spend_week", "label": "week"}
    plan = resolve_chrono_advance_plan(ctx, est, tier="A")
    assert plan and plan.get("kind") == "add_days"
    commit_chrono_advance(ctx, plan, source="test")
    assert ctx["chrono"]["day"] >= 8


def test_commit_time_skip_via_plan_tier_b():
    ctx = _ctx()
    est = {"minutes_passed": 60, "source": "elapsed"}
    out = commit_time_skip_via_plan(ctx, est, tier="B", elapsed="next_phase", source="test")
    assert out
    assert band_index_for_minutes(ctx["chrono"]["minutes"]) > band_index_for_minutes(9 * 60)


def test_montage_heuristic_does_not_commit():
    from engine.analyst.time_skip import resolve_and_apply_time_skip

    ctx = _ctx(time_pressure=0)
    msg = "Three days later, Jordan finally opened the door."
    out = resolve_and_apply_time_skip(
        ctx,
        user_input=msg,
        narration="",
        apply_commit=True,
        analyst_affirmed=None,
    )
    assert out and not out.get("committed")
    ctx.pop("_time_skip_gate", None)
    ctx["chrono"]["time_pressure"] = TIME_PRESSURE_HEURISTIC_MIN
    out2 = resolve_and_apply_time_skip(
        ctx,
        user_input=msg,
        narration="",
        apply_commit=True,
        analyst_affirmed=None,
    )
    assert out2 and not out2.get("committed")
    assert ctx["chrono"]["day"] == 1
