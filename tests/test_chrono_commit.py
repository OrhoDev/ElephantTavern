"""Band-native chrono commit plans, time_pressure, and the per-turn advance_chrono tick."""

from __future__ import annotations

from engine.chrono_bands import band_for_minutes, band_index_for_minutes
from engine.chrono_commit import (
    TIME_PRESSURE_HEURISTIC_MIN,
    commit_chrono_advance,
    commit_time_skip_via_plan,
    get_time_pressure,
    resolve_chrono_advance_plan,
)
from engine.context import advance_chrono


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


def test_advance_chrono():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 5,
            "tick_opt_in": True,
            "minutes": 100,
            "day": 1,
        }
    }

    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 105
    assert res["day"] == 1

    # Time skip that rolls over a day (24 * 60 = 1440)
    ctx["chrono"]["minutes"] = 1438
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 3  # 1438 + 5 = 1443 -> 1443 - 1440 = 3
    assert res["day"] == 2

    # Large skip (e.g. sleep 8 hours = 480 minutes)
    ctx["chrono"]["minutes_per_turn"] = 480
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 483
    assert res["day"] == 2


def test_advance_chrono_stays_put_when_rate_is_zero():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 0,
            "minutes": 9 * 60,
            "day": 5,
        }
    }
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 9 * 60
    assert res["day"] == 5


def test_advance_chrono_retires_legacy_five_minute_default():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 5,
            "minutes": 9 * 60,
            "day": 5,
        }
    }
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 9 * 60
    assert res["day"] == 5
    assert res["minutes_per_turn"] == 0
    assert res["tick_opt_in"] is False


def test_advance_chrono_honors_opt_in_five_minute_rate():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 5,
            "tick_opt_in": True,
            "minutes": 9 * 60,
            "day": 5,
        }
    }
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 9 * 60 + 5
    assert res["day"] == 5


def test_pass_adds_exactly_that_much_every_time():
    from engine.analyst import commit_time_skip

    for start, span, day, clock in (
        (9 * 60, 30, 1, 9 * 60 + 30),
        (22 * 60, 8 * 60, 2, 6 * 60),
        (20 * 60, 30 * 60, 3, 2 * 60),
    ):
        ctx = _ctx(minutes=start, day=1)
        assert commit_time_skip(ctx, span, source="slash_pass")
        assert (ctx["chrono"]["day"], ctx["chrono"]["minutes"]) == (day, clock)

    ctx = _ctx(minutes=600, day=1)
    commit_time_skip(ctx, 30, source="slash_pass")
    commit_time_skip(ctx, 30, source="slash_pass")
    assert ctx["chrono"]["minutes"] == 660, "twice before the next turn counts twice"


def test_minutes_past_midnight_reach_the_next_day():
    for plan in (
        {"kind": "legacy_minutes", "minutes_passed": 120},
        {"kind": "add_days", "day_delta": 0, "minute_delta": 120},
    ):
        ctx = _ctx(minutes=23 * 60, day=1)
        commit_chrono_advance(ctx, plan)
        assert ctx["chrono"]["day"] == 2
