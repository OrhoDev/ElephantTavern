"""Physical-state analyst extractions bypass the 8B validator LLM."""

from engine.analyst import (
    _physical_validator_bypass,
    execute_analyst_pipeline,
    run_bulk_validator,
)


def test_physical_validator_bypass_gate():
    assert _physical_validator_bypass({"type": "vitals_delta", "entity": "Kim"}) is True
    assert _physical_validator_bypass(
        {"type": "attribute", "attribute": "location.current", "new_value": "Costco"}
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
                '{"type": "vitals_delta", "entity": "Kim Pine", "impact_severity": "minor", "confidence": 0.7},'
                '{"type": "attribute", "entity": "Kim Pine", "attribute": "location.current", "new_value": "Costco", "confidence": 0.75}'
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
                "name": "Kim Pine",
                "character_id": "kim",
                "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
            }
        ],
        "turn_count": 2,
        "memory_session_id": "1",
    }
    out = execute_analyst_pipeline("Kim drives to Costco.", ctx, ask_fn, persist_changes=False)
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
                '{"type": "attribute", "entity": "Kim Pine", "attribute": "status.mood", "new_value": "annoyed", "confidence": 0.7},'
                '{"type": "relation", "subject": "Kim Pine", "predicate": "trusts", "object": "Jack Doyle", "confidence": 0.7}'
                "]}",
                0,
                0,
                "",
            )
        calls.append("validate")
        return '{"validations": [{"id": 0, "status": "clean"}]}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Kim Pine"}, {"name": "Jack Doyle"}],
        "turn_count": 2,
        "memory_session_id": "1",
        "systems": {"analyst_strict": True},
    }
    out = execute_analyst_pipeline("Kim softens a little.", ctx, ask_fn, persist_changes=False)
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
                '{"type": "attribute", "entity": "Kim Pine", "attribute": "status.mood", "new_value": "annoyed", "confidence": 0.7}'
                "]}",
                0,
                0,
                "",
            )
        calls.append("validate")
        return '{"validations": []}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Kim Pine", "character_id": "kim", "state": {}}],
        "turn_count": 2,
        "memory_session_id": "1",
    }
    out = execute_analyst_pipeline("Kim scowls.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "skipped"
    assert calls == []
    bypass = out.get("validation_bypass") or {}
    assert not bypass.get("validator_called")


def test_run_bulk_validator_noop_on_empty():
    def ask_fn(*_a, **_kw):
        raise AssertionError("validator should not run")

    assert run_bulk_validator([], {}, ask_fn) == {}
