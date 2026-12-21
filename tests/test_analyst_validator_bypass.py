"""Physical-state analyst extractions bypass the 8B validator LLM."""

from engine.analyst import (
    _physical_validator_bypass,
    execute_analyst_pipeline,
    run_bulk_validator,
)


def test_physical_validator_bypass_gate():
    assert _physical_validator_bypass({"type": "vitals_delta", "entity": "Ren"}) is True
    assert _physical_validator_bypass(
        {"type": "attribute", "attribute": "location.current", "new_value": "Crossing Gate"}
    ) is True
    assert _physical_validator_bypass(
        {"type": "attribute", "attribute": "inventory.hot_dog", "new_value": True}
    ) is True
    assert _physical_validator_bypass(
        {"type": "attribute", "attribute": "status.mood", "new_value": "annoyed"}
    ) is True
    assert _physical_validator_bypass(
        {"type": "relation", "subject": "A", "predicate": "trusts", "object": "B"}
    ) is False


def test_pipeline_skips_validator_for_physical_only_extractions():
    calls: list[str] = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "vitals_delta", "entity": "Ren Carver", "impact_severity": "minor", "confidence": 0.7},'
                '{"type": "attribute", "entity": "Ren Carver", "attribute": "location.current", "new_value": "Crossing Gate", "confidence": 0.75}'
                "]}",
                0,
                0,
                "",
            )
        calls.append("validate")
        return '{"validations": []}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [
            {
                "name": "Ren Carver",
                "character_id": "ren",
                "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
            }
        ],
        "turn_count": 2,
        "memory_session_id": "1",
    }
    out = execute_analyst_pipeline("Ren drives to Crossing Gate.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "success"
    assert calls == []
    bypass = out.get("validation_bypass") or {}
    assert bypass.get("physical_count") == 2
    assert bypass.get("validator_called") is False
    committed = [e for e in out.get("extractions") or [] if e.get("committed")]
    assert len(committed) >= 1


def test_pipeline_validates_semantic_changes_only():
    calls: list[str] = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Ren Carver", "attribute": "status.mood", "new_value": "annoyed", "confidence": 0.7},'
                '{"type": "relation", "subject": "Ren Carver", "predicate": "trusts", "object": "Jordan Reed", "confidence": 0.7}'
                "]}",
                0,
                0,
                "",
            )
        calls.append("validate")
        return '{"validations": [{"id": 0, "status": "clean"}]}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
        "turn_count": 2,
        "memory_session_id": "1",
        "systems": {"analyst_strict": True},
    }
    out = execute_analyst_pipeline("Ren softens a little.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "success"
    assert calls == ["validate"]
    bypass = out.get("validation_bypass") or {}
    assert bypass.get("physical_count") == 0
    assert bypass.get("validated_count") == 1


def test_pipeline_skips_validator_for_mood_only():
    calls: list[str] = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Ren Carver", "attribute": "status.mood", "new_value": "annoyed", "confidence": 0.7}'
                "]}",
                0,
                0,
                "",
            )
        calls.append("validate")
        return '{"validations": []}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Ren Carver", "character_id": "ren", "state": {}}],
        "turn_count": 2,
        "memory_session_id": "1",
    }
    out = execute_analyst_pipeline("Ren scowls.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "skipped"
    assert calls == []
    bypass = out.get("validation_bypass") or {}
    assert not bypass.get("validator_called")


def test_run_bulk_validator_noop_on_empty():
    def ask_fn(*_a, **_kw):
        raise AssertionError("validator should not run")

    assert run_bulk_validator([], {}, ask_fn) == {}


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
