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
    assert _rejects_legacy_thinking_budget("gemini-3.1-flash-lite-preview")
    assert not _rejects_legacy_thinking_budget("gemini-3.5-flash")
    assert _rejects_sampling_params("gemini-3.6-flash")
    assert not _rejects_sampling_params("gemini-3.5-flash")


def test_gemini_36_config_omits_rejected_fields():
    from engine.engine_gemini import _build_config

    cfg = _build_config("sys", 0.2, 400, top_p=0.9, model_id="gemini-3.6-flash")
    dumped = cfg.model_dump(exclude_none=True)
    assert "temperature" not in dumped
    assert "top_p" not in dumped
    think = dumped.get("thinking_config") or {}
    assert think.get("include_thoughts") is False
    assert "thinking_budget" not in think

    cfg_ok = _build_config("sys", 0.2, 400, top_p=0.9, model_id="gemini-3.5-flash")
    dumped_ok = cfg_ok.model_dump(exclude_none=True)
    assert dumped_ok.get("temperature") == 0.2
    assert dumped_ok.get("thinking_config", {}).get("thinking_budget") == 0
    assert dumped_ok.get("thinking_config", {}).get("include_thoughts") is False


def test_gemini_35_forwards_regen_sampling():
    from engine.engine_gemini import _build_config

    cfg = _build_config(
        "sys",
        1.0,
        400,
        top_p=0.95,
        model_id="gemini-3.5-flash",
        seed=7,
        frequency_penalty=0.5,
        presence_penalty=0.8,
        top_k=64,
    )
    dumped = cfg.model_dump(exclude_none=True)
    assert dumped.get("temperature") == 1.0
    assert dumped.get("seed") == 7
    assert dumped.get("top_k") == 64
    assert "frequency_penalty" not in dumped
    assert "presence_penalty" not in dumped


def test_extract_visible_text_skips_thought_parts_without_sdk_text():
    from types import SimpleNamespace

    from engine.engine_gemini import _extract_visible_text

    class _BoomText:
        @property
        def text(self):
            raise AssertionError("response.text must not be used")

    part_thought = SimpleNamespace(text="secret reasoning", thought=True, thought_signature=b"x")
    part_visible = SimpleNamespace(text="Hello Ren.", thought=False, thought_signature=b"sig")
    response = _BoomText()
    response.candidates = [
        SimpleNamespace(content=SimpleNamespace(parts=[part_thought, part_visible]))
    ]
    assert _extract_visible_text(response) == "Hello Ren."


def test_gemini_part_warning_filter_drops_thought_signature_noise():
    import logging

    from engine.engine_gemini import _SuppressGeminiPartWarnings

    filt = _SuppressGeminiPartWarnings()
    rec = logging.LogRecord(
        name="google.genai.types",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="Warning: there are non-text parts in the response: ['thought_signature'], returning concatenated text result from text parts.",
        args=(),
        exc_info=None,
    )
    assert filt.filter(rec) is False
    ok = logging.LogRecord(
        name="google.genai.types",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="rate limited",
        args=(),
        exc_info=None,
    )
    assert filt.filter(ok) is True


def test_gemini_config_accepts_analyst_null_unions():
    from engine.analyst.schema import ANALYST_EXTRACTION_SCHEMA
    from engine.engine_gemini import _build_config

    cfg = _build_config(
        "sys",
        0.1,
        400,
        model_id="gemini-3.1-flash-lite-preview",
        json_schema=ANALYST_EXTRACTION_SCHEMA,
        json_schema_name="analyst_extraction",
    )
    dumped = cfg.model_dump(exclude_none=True)
    assert dumped.get("response_mime_type") == "application/json"
    assert dumped.get("response_schema")


def test_gemini_safety_normalize_defaults_to_least_restrictive():
    from engine.gemini_safety import DEFAULT_THRESHOLD, normalize_gemini_safety_threshold

    assert DEFAULT_THRESHOLD == "none"
    assert normalize_gemini_safety_threshold("none") == "none"
    assert normalize_gemini_safety_threshold("block_none") == "none"
    # Locked product policy: tighter values still resolve to least-restrictive.
    assert normalize_gemini_safety_threshold("high") == "none"
    assert normalize_gemini_safety_threshold("block_only_high") == "none"


def test_sync_gemini_call_is_bounded_and_stream_is_not(monkeypatch):
    from engine.providers import gemini as gemini_mod

    seen: list[int | None] = []

    def fake_client(api_key="", *, timeout_ms=None):
        seen.append(timeout_ms)
        return None, "API Error: stopped in test"

    monkeypatch.setattr(gemini_mod, "_client", fake_client)
    gemini_mod.ask("hello")

    async def _drain():
        async for _chunk in gemini_mod.ask_stream("hello"):
            pass

    import asyncio

    asyncio.run(_drain())
    assert seen == [gemini_mod._SYNC_HTTP_TIMEOUT_MS, None]


def test_stream_prefix_cache_uses_bounded_client(monkeypatch):
    from engine.providers import gemini as gemini_mod

    seen: list[int | None] = []
    made: list[object] = []

    class _Dummy:
        pass

    def fake_client(api_key="", *, timeout_ms=None):
        client = _Dummy()
        seen.append(timeout_ms)
        made.append(client)
        return client, ""

    captured: dict = {}

    def fake_prepare(client, **_kwargs):
        captured["client"] = client
        return "prompt", None, {}

    monkeypatch.setattr(gemini_mod, "_client", fake_client)
    monkeypatch.setattr(gemini_mod, "_prepare_gemini_prefix_request", fake_prepare)

    async def _drain():
        async for _chunk in gemini_mod.ask_stream(
            "hello",
            prompt_stable="stable",
            prompt_volatile="volatile",
        ):
            pass

    import asyncio

    asyncio.run(_drain())
    assert seen == [None, gemini_mod._SYNC_HTTP_TIMEOUT_MS]
    assert captured["client"] is made[1]


def test_gemini_safety_settings_default_is_block_none():
    from engine.engine_gemini import _safety_settings
    from google.genai import types

    settings = _safety_settings()
    assert settings
    assert all(s.threshold == types.HarmBlockThreshold.BLOCK_NONE for s in settings)
    names = {getattr(s.category, "name", str(s.category)) for s in settings}
    assert any("SEXUALLY_EXPLICIT" in n or "HARM_CATEGORY_SEXUALLY_EXPLICIT" in n for n in names) or len(settings) >= 4
