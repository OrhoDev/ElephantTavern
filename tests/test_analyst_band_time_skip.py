"""Band-native analyst time_skip resolution and commit."""

from engine.chrono.bands import band_for_minutes
from engine.chrono.commit import commit_time_skip_from_analyst
from engine.chrono.plan import resolve_analyst_time_skip_plan
from engine.analyst.time_skip import normalize_time_skip_change
from engine.ese.apply import apply_ese_ops


def _ctx(minutes: int = 1110, day: int = 1):
    return {
        "turn_count": 3,
        "chrono": {"enabled": True, "day": day, "minutes": minutes, "start_weekday": 0},
    }


def test_forward_rule_evening_to_morning_next_day():
    ctx = _ctx(minutes=1110)
    plan = resolve_analyst_time_skip_plan({"type": "time_skip", "band": "morning", "day_delta": 0}, ctx)
    assert plan and plan["kind"] == "land_band"
    marker = commit_time_skip_from_analyst(ctx, {"type": "time_skip", "band": "morning", "confidence": 0.9})
    assert marker
    assert int(ctx["chrono"]["day"]) == 2
    assert band_for_minutes(int(ctx["chrono"]["minutes"])) == "Morning"


def test_overnight_wake_with_explicit_day_delta():
    ctx = _ctx(minutes=1110)
    change = {
        "type": "time_skip",
        "band": "morning",
        "day_delta": 1,
        "confidence": 0.92,
        "evidence": "wake_up",
    }
    marker = commit_time_skip_from_analyst(ctx, change)
    assert marker
    assert band_for_minutes(int(ctx["chrono"]["minutes"])) == "Morning"


def test_legacy_elapsed_overnight_normalizes_to_band():
    row = normalize_time_skip_change({"type": "time_skip", "elapsed": "overnight", "confidence": 0.8})
    assert row
    assert row["band"] == "morning"
    assert row["day_delta"] == 1


def test_ese_apply_commits_band_only_time_skip():
    ctx = _ctx(minutes=900)
    ops = [
        {
            "type": "time_skip",
            "band": "evening",
            "day_delta": 0,
            "confidence": 0.95,
            "committed": True,
        }
    ]
    out = apply_ese_ops(ops, ctx, persist_changes=False)
    applied = out.get("applied_ops") or []
    assert len(applied) == 1
    assert band_for_minutes(int(ctx["chrono"]["minutes"])) == "Evening"


def test_the_band_it_already_is_does_not_cost_a_day():
    ctx = _ctx(minutes=540)
    commit_time_skip_from_analyst(ctx, {"type": "time_skip", "band": "morning", "confidence": 0.9})
    assert (ctx["chrono"]["day"], ctx["chrono"]["minutes"]) == (1, 540)

    ctx = _ctx(minutes=540)
    commit_time_skip_from_analyst(ctx, {"type": "time_skip", "band": "morning", "day_delta": 1, "confidence": 0.9})
    assert (ctx["chrono"]["day"], ctx["chrono"]["minutes"]) == (2, 480)
