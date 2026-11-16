"""Analyst usage has to land in the turn token snapshots, not only the counters."""

from types import SimpleNamespace

from engine.pipeline.turn_post_sync import apply_analyst_usage_to_turn_totals


def _tc():
    return SimpleNamespace(
        turn_p_tokens=1000,
        turn_c_tokens=160,
        context={"total_prompt_tokens": 1000, "total_completion_tokens": 160},
        diagnostics={
            "token_totals_this_turn": {"prompt": 1000, "completion": 160},
            "turn_tokens": {"prompt": 1000, "completion": 160, "total": 1160},
        },
    )


def test_analyst_usage_republishes_turn_and_session_totals():
    tc = _tc()
    apply_analyst_usage_to_turn_totals(
        tc,
        {"prompt_tokens": 400, "completion_tokens": 8, "calls": 1},
    )
    assert tc.turn_p_tokens == 1400
    assert tc.turn_c_tokens == 168
    assert tc.diagnostics["token_totals_narrator"] == {"prompt": 1000, "completion": 160}
    assert tc.diagnostics["token_totals_this_turn"] == {"prompt": 1400, "completion": 168}
    assert tc.diagnostics["token_totals_session"]["prompt"] == 1400
    assert tc.diagnostics["turn_tokens"]["total"] == 1568
    assert tc.context["total_prompt_tokens"] == 1400
    assert tc.diagnostics["analyst_tokens"]["calls"] == 1


def test_empty_analyst_usage_does_not_invent_tokens():
    tc = _tc()
    apply_analyst_usage_to_turn_totals(tc, {})
    assert tc.turn_p_tokens == 1000
    assert tc.diagnostics["token_totals_narrator"]["prompt"] == 1000
    assert tc.diagnostics["token_totals_this_turn"]["prompt"] == 1000
    assert tc.context["total_prompt_tokens"] == 1000
