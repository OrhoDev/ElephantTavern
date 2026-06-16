"""Sprint 2 regression tests."""

from engine.analyst import execute_analyst_pipeline, run_bulk_validator
from engine.chronicle import maybe_refresh_chronicle


def test_extractor_only_skips_when_no_changes():
    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append("analyst")
        return '{"changes": []}', 0, 0, ""

    out = execute_analyst_pipeline(
        "The sky is blue.",
        {"scene": "field", "characters": [], "turn_count": 1, "memory_session_id": "1"},
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "skipped"
    assert out.get("classification", {}).get("state_relevant") is False
    assert len(calls) == 1


def test_bulk_validator_single_call_for_multiple_items():
    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append(prompt)
        return (
            '{"validations": [{"id": 0, "status": "clean"}, {"id": 1, "status": "contradiction"}]}',
            0,
            0,
            "",
        )

    items = [
        (0, {"type": "attribute", "entity": "A", "attribute": "status.mood", "new_value": "calm"}),
        (1, {"type": "attribute", "entity": "B", "attribute": "inventory.key", "new_value": True}),
    ]
    out = run_bulk_validator(items, {"A": {}}, ask_fn)
    assert out[0] == "clean"
    assert out[1] == "contradiction"
    assert len(calls) == 1


def test_chronicle_skips_before_two_turns():
    ctx = {"turn_count": 1, "scene": "test"}
    assert maybe_refresh_chronicle(ctx, [], force=False) is None
    assert "session_chronicle" not in ctx
