"""Phase 2: analyst validate → re-extract once."""

from unittest.mock import patch

from engine.analyst import execute_analyst_pipeline


def _mood_change(conf=0.7):
    return (
        '{"changes": [{"type": "attribute", "entity": "Maki", "attribute": "status.mood",'
        ' "old_value": "calm", "new_value": "hostile", "confidence": '
        + str(conf)
        + "}]}"
    )


def _run(ask_fn, te):
    ctx = {
        "scene": "hall",
        "characters": [{"name": "Maki", "character_id": "maki", "state": {"stats": {}}}],
        "turn_count": 2,
        "memory_session_id": "1",
        "token_economy": te,
        "_dpr_mode": "social",
        "_turn_witnesses": ["Maki"],
    }

    def fake_eid(name, world_id=None):
        n = str(name or "").strip().lower()
        if n == "maki":
            return 42
        if n == "hall":
            return 7
        return None

    with patch("engine.analyst.get_entity_id_by_name", side_effect=fake_eid), patch(
        "engine.analyst.resolve_entity_attributes_for_context",
        return_value={42: {}, 7: {}},
    ), patch("engine.ese_apply.apply_ese_ops", return_value={"vitals_applied": {}}):
        return execute_analyst_pipeline(
            "User: I glare.\nNarrator: Maki looks wary.",
            ctx,
            ask_fn,
            persist_changes=False,
        )


def test_analyst_validate_retry_once_on_contradiction():
    calls = []

    def ask_fn(prompt, system="", **kw):
        text = str(prompt or "")
        if "CORRECTIVE RETRY" in text or "Rejected extractions" in text:
            calls.append("extractor_retry")
            return (
                '{"changes": [{"type": "attribute", "entity": "Maki", "attribute": "status.mood",'
                ' "old_value": "calm", "new_value": "wary", "confidence": 0.7}]}',
                0,
                0,
                "",
            )
        if "Extract durable" in text or "TYPE FIELD" in text:
            calls.append("extractor")
            return (_mood_change(0.7), 0, 0, "")
        calls.append("validator")
        if calls.count("validator") == 1:
            return (
                '{"validations": [{"id": 0, "status": "contradiction", "reason": "mood unsupported"}]}',
                0,
                0,
                "",
            )
        return (
            '{"validations": [{"id": 0, "status": "clean", "reason": "mood shift supported"}]}',
            0,
            0,
            "",
        )

    out = _run(ask_fn, {"analyst_validate_retry": True})

    assert out.get("status") == "success"
    retry = out.get("validate_retry") or {}
    assert retry.get("attempted") is True
    assert retry.get("first_contradiction_count") == 1
    assert calls.count("extractor") == 1
    assert calls.count("extractor_retry") == 1
    assert calls.count("validator") == 2


def test_analyst_no_retry_when_flag_off():
    calls = []

    def ask_fn(prompt, system="", **kw):
        text = str(prompt or "")
        if "Extract durable" in text or "TYPE FIELD" in text:
            calls.append("extractor")
            return (_mood_change(0.7), 0, 0, "")
        calls.append("validator")
        return (
            '{"validations": [{"id": 0, "status": "contradiction", "reason": "mood unsupported"}]}',
            0,
            0,
            "",
        )

    out = _run(ask_fn, {})

    assert (out.get("validate_retry") or {}).get("attempted") is False
    assert calls.count("extractor") == 1
    assert calls.count("validator") == 1
    exts = out.get("extractions") or []
    contradicted = [e for e in exts if e.get("flag") == "contradiction"]
    assert contradicted
