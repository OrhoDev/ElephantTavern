"""Phase 2: analyst validate → re-extract once."""

from unittest.mock import patch

from engine.analyst import execute_analyst_pipeline


def _mood_change(conf=0.7):
    return (
        '{"changes": [{"type": "attribute", "entity": "Kesh", "attribute": "status.mood",'
        ' "old_value": "calm", "new_value": "hostile", "confidence": '
        + str(conf)
        + "}]}"
    )


def _run(ask_fn, te):
    ctx = {
        "scene": "hall",
        "characters": [{"name": "Kesh", "character_id": "guild_officer_kesh", "state": {"stats": {}}}],
        "turn_count": 2,
        "memory_session_id": "1",
        "token_economy": te,
        "_dpr_mode": "social",
        "_turn_witnesses": ["Kesh"],
    }

    def fake_eid(name, world_id=None):
        n = str(name or "").strip().lower()
        if n == "guild_officer_kesh":
            return 42
        if n == "hall":
            return 7
        return None

    with patch("engine.analyst.get_entity_id_by_name", side_effect=fake_eid), patch(
        "engine.analyst.resolve_entity_attributes_for_context",
        return_value={42: {}, 7: {}},
    ), patch("engine.ese_apply.apply_ese_ops", return_value={"vitals_applied": {}}):
        return execute_analyst_pipeline(
            "User: I glare.\nNarrator: Kesh looks wary.",
            ctx,
            ask_fn,
            persist_changes=False,
        )


def test_analyst_does_not_reextract_on_validate_retry_flag():
    calls = []

    def ask_fn(prompt, system="", **kw):
        text = str(prompt or "")
        if "Extract durable" in text or "TYPE FIELD" in text:
            calls.append("extractor")
            return (
                '{"changes": [{"type": "attribute", "entity": "Kesh", '
                '"attribute": "location.current", "new_value": "Training hall", "confidence": 0.9}]}',
                0,
                0,
                "",
            )
        calls.append("other")
        return '{"validations": []}', 0, 0, ""

    out = _run(ask_fn, {"analyst_validate_retry": True})
    assert out.get("status") == "success"
    assert (out.get("validate_retry") or {}).get("attempted") is False
    assert calls == ["extractor"]


def test_analyst_no_validator_call():
    calls = []

    def ask_fn(prompt, system="", **kw):
        text = str(prompt or "")
        if "Extract durable" in text or "TYPE FIELD" in text:
            calls.append("extractor")
            return (_mood_change(0.7), 0, 0, "")
        calls.append("validator")
        return '{"validations": [{"id": 0, "status": "contradiction"}]}', 0, 0, ""

    out = _run(ask_fn, {})
    assert calls == ["extractor"]
    assert not any(e.get("flag") == "contradiction" for e in (out.get("extractions") or []) if e.get("attribute") == "status.mood" and e.get("committed"))
