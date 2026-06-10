"""Sprint 2 regression tests."""

from engine.analyst import execute_analyst_pipeline
from engine.chronicle import maybe_refresh_chronicle


def test_classifier_result_in_analyst_output():
    calls = []

    def clf_fn(prompt, system="", **kw):
        calls.append("classifier")
        return '{"state_relevant": false, "confidence": 0.95, "categories": []}', 0, 0, ""

    def ask_fn(prompt, system="", **kw):
        calls.append("analyst")
        return '{"changes": []}', 0, 0, ""

    out = execute_analyst_pipeline(
        "The sky is blue.",
        {"scene": "field", "characters": [], "turn_count": 1, "memory_session_id": "1"},
        ask_fn,
        classifier_ask_fn=clf_fn,
        persist_changes=False,
    )
    assert out.get("status") == "skipped"
    assert out.get("classification", {}).get("state_relevant") is False
    assert "classifier" in calls


def test_chronicle_skips_before_two_turns():
    ctx = {"turn_count": 1, "scene": "test"}
    assert maybe_refresh_chronicle(ctx, [], force=False) is None
    assert "session_chronicle" not in ctx
