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


def test_gemini_safety_normalize_defaults_to_least_restrictive():
    from engine.gemini_safety import DEFAULT_THRESHOLD, normalize_gemini_safety_threshold

    assert DEFAULT_THRESHOLD == "none"
    assert normalize_gemini_safety_threshold("none") == "none"
    assert normalize_gemini_safety_threshold("block_none") == "none"
    assert normalize_gemini_safety_threshold("high") == "high"
    assert normalize_gemini_safety_threshold("block_only_high") == "high"


def test_gemini_safety_settings_default_is_block_none(monkeypatch):
    monkeypatch.setattr("engine.gemini_safety.load_gemini_safety_threshold", lambda: "none")
    from engine.engine_gemini import _safety_settings
    from google.genai import types

    settings = _safety_settings()
    assert settings
    assert all(s.threshold == types.HarmBlockThreshold.BLOCK_NONE for s in settings)
    names = {getattr(s.category, "name", str(s.category)) for s in settings}
    assert any("SEXUALLY_EXPLICIT" in n or "HARM_CATEGORY_SEXUALLY_EXPLICIT" in n for n in names) or len(settings) >= 4
