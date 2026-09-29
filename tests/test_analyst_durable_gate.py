"""Durable gate is not on the play path. Extract always runs when analyst is on."""

from engine.analyst import execute_analyst_pipeline


def _ctx(**systems):
    return {
        "scene": "Street",
        "characters": [{"name": "Kim Pine"}],
        "turn_count": 2,
        "memory_session_id": "1",
        "_dpr_mode": "social",
        "systems": {"analyst": True, **systems},
    }


def test_gate_off_single_extract_call():
    calls = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            calls.append(("extract", kw.get("json_schema_name")))
            return '{"changes": []}', 0, 0, ""
        calls.append(("other", kw.get("json_schema_name")))
        return '{"validations": []}', 0, 0, ""

    execute_analyst_pipeline("Kim nods.", _ctx(), ask_fn, persist_changes=False)
    assert calls == [("extract", "analyst_extraction")]


def test_durable_gate_flag_does_not_add_a_call():
    calls = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            calls.append("extract")
            return '{"changes": []}', 0, 0, ""
        calls.append(kw.get("json_schema_name") or "other")
        return '{"durable_change": "none", "confidence": 0.9}', 0, 0, ""

    out = execute_analyst_pipeline(
        "Kim smiles.",
        _ctx(analyst_durable_gate=True),
        ask_fn,
        persist_changes=False,
    )
    assert calls == ["extract"]
    assert out.get("reason") != "durable_gate_none"
