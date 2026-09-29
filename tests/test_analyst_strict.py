"""Strict Mode: live play runs the analyst inline instead of deferring."""

from api.routers.play import _play_defer_analyst


def test_play_helper_keeps_deferred_by_default():
    ctx = {"systems": {"analyst": True, "memory": True}}
    assert _play_defer_analyst(ctx) is True
    assert "analyst_validate_retry" not in (ctx.get("token_economy") or {})


def test_play_helper_disables_defer_when_strict():
    ctx = {
        "systems": {
            "analyst_strict": True,
            "analyst": False,
            "analyst_fast_path": True,
            "memory": True,
        },
    }
    assert _play_defer_analyst(ctx) is False
    assert ctx["systems"]["analyst"] is True
    assert ctx["systems"]["analyst_fast_path"] is False
    assert ctx["systems"].get("analyst_durable_gate") is False
    assert ctx["token_economy"]["analyst_validate_retry"] is True
