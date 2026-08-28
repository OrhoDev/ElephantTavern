from engine.engine_gemini import (
    _is_thinking_capable_model,
    _rejects_legacy_thinking_budget,
    _rejects_sampling_params,
)


def test_thinking_capable_models():
    assert _is_thinking_capable_model("gemini-3-flash-preview")
    assert _is_thinking_capable_model("gemini-2.5-flash")
    assert not _is_thinking_capable_model("gemini-1.5-pro")


def test_gemini_36_rejects_legacy_thinking_budget():
    assert _rejects_legacy_thinking_budget("gemini-3.6-flash")
    assert _rejects_legacy_thinking_budget("gemini-3.5-flash-lite")
    assert not _rejects_legacy_thinking_budget("gemini-3.5-flash")
    assert _rejects_sampling_params("gemini-3.6-flash")
    assert not _rejects_sampling_params("gemini-3.5-flash")


def test_gemini_36_config_omits_rejected_fields():
    from engine.engine_gemini import _build_config

    cfg = _build_config("sys", 0.2, 400, top_p=0.9, model_id="gemini-3.6-flash")
    dumped = cfg.model_dump(exclude_none=True)
    assert "temperature" not in dumped
    assert "top_p" not in dumped
    assert "thinking_config" not in dumped

    cfg_ok = _build_config("sys", 0.2, 400, top_p=0.9, model_id="gemini-3.5-flash")
    dumped_ok = cfg_ok.model_dump(exclude_none=True)
    assert dumped_ok.get("temperature") == 0.2
    assert dumped_ok.get("thinking_config", {}).get("thinking_budget") == 0
