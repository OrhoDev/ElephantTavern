"""Tier A/B regex tripwire; tier B affirmation via analyst extract (no elapsed classifier)."""

from unittest.mock import MagicMock


def _ctx(**chrono):
    base = {
        "turn_count": 3,
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
    }
    if chrono:
        base["chrono"].update(chrono)
    return base


def test_plan_three_days_later_tier_b_analyst_declines_no_commit():
    from engine.analyst.time_skip import (
        apply_regex_to_time_skip_extractions,
        classify_time_skip_tier,
        maybe_inject_explicit_time_skip,
        _estimate_time_skip_candidate,
    )

    msg = "The concert is three days later."
    ctx = _ctx()
    est = _estimate_time_skip_candidate(msg, ctx)
    assert est and est.get("source") == "counted_span"
    assert classify_time_skip_tier(est, msg) is None

    dropped = apply_regex_to_time_skip_extractions(
        [{"type": "time_skip", "confidence": 0.9}],
        ctx,
        user_input=msg,
    )
    assert dropped == []

    ctx["_analyst_extract_ran"] = True
    rows = maybe_inject_explicit_time_skip("", [], ctx, user_input=msg, narration="")
    assert rows == []
    assert ctx["chrono"]["day"] == 1


def test_montage_spend_week_does_not_commit_without_analyst():
    from engine.analyst.time_skip import resolve_and_apply_time_skip

    ctx = _ctx()
    msg = "They spend the week preparing for Saturday."
    classifier = MagicMock()
    out = resolve_and_apply_time_skip(
        ctx,
        user_input=msg,
        narration="Saturday arrives.",
        classifier_ask_fn=classifier,
        apply_commit=True,
    )
    assert not (out and out.get("committed"))
    classifier.assert_not_called()
    assert ctx["chrono"]["day"] == 1


def test_closed_clock_fallback_only_after_extractor_error():
    from engine.analyst.time_skip import (
        apply_closed_form_time_fallback,
        maybe_inject_explicit_time_skip,
    )

    ctx = _ctx()
    line = "I wait three hours later."
    rows = maybe_inject_explicit_time_skip("", [], ctx, user_input=line, narration="Next morning.")
    assert rows == []
    rows = maybe_inject_explicit_time_skip(
        "",
        [],
        ctx,
        user_input=line,
        narration="Next morning.",
        allow_closed_fallback=True,
    )
    assert any(r.get("type") == "time_skip" for r in rows)
    assert ctx["chrono"]["day"] == 1
    phrase = apply_closed_form_time_fallback(ctx, "Next morning we leave.")
    assert phrase is None
    moved = apply_closed_form_time_fallback(ctx, line)
    assert moved and moved.get("committed")
    assert ctx["chrono"]["minutes"] != 9 * 60


def test_analyst_ran_omits_time_skip_fail_closed():
    from engine.analyst.time_skip import maybe_inject_explicit_time_skip

    ctx = _ctx()
    msg = "Three days later, the rain had stopped."
    ctx["_analyst_extract_ran"] = True
    rows = maybe_inject_explicit_time_skip("", [], ctx, user_input=msg, narration="")
    assert rows == []
    assert ctx["chrono"]["day"] == 1


def test_history_isolation_inject_ignores_history_span():
    from engine.analyst import maybe_inject_explicit_time_skip

    ctx = _ctx()
    full_message = (
        "<recent_history>\nNarrator: Three days later the war ended.\n</recent_history>\n\n"
        "Player: Ren smiles.\nNarrator: She nods."
    )
    rows = maybe_inject_explicit_time_skip(full_message, [], ctx)
    assert rows == []


def test_inject_uses_turn_fields_not_history():
    from engine.analyst import maybe_inject_explicit_time_skip

    ctx = _ctx()
    ctx["_turn_user_input"] = "They spend the week preparing for Saturday."
    ctx["_turn_narration"] = "Saturday morning."
    full_message = (
        "<recent_history>\nNarrator: Three days later something else.\n</recent_history>\n\n"
        "Player: unrelated\nNarrator: unrelated"
    )
    rows = maybe_inject_explicit_time_skip(full_message, [], ctx)
    assert rows == []


def test_analyst_extract_affirms_tier_b_commit():
    from engine.analyst.time_skip import (
        apply_regex_to_time_skip_extractions,
        resolve_and_apply_time_skip,
    )

    ctx = _ctx()
    msg = "Three days later, Jordan finally opened the door."

    rows = apply_regex_to_time_skip_extractions(
        [{"type": "time_skip", "confidence": 0.88}],
        ctx,
        user_input=msg,
    )
    assert len(rows) == 1
    assert rows[0]["minutes_passed"] == 3 * 24 * 60

    out = resolve_and_apply_time_skip(
        ctx,
        user_input=msg,
        narration="",
        apply_commit=True,
        analyst_affirmed=True,
        elapsed="next_phase",
    )
    assert out and out.get("committed")
    assert out.get("tier") == "B"
    assert ctx["chrono"]["day"] == 1
    from engine.chrono_bands import band_for_minutes

    assert band_for_minutes(ctx["chrono"]["minutes"]) == "Midday"
