from engine.engine_gemini import _is_thinking_capable_model


def test_thinking_capable_models():
    assert _is_thinking_capable_model("gemini-3-flash-preview")
    assert _is_thinking_capable_model("gemini-2.5-flash")
    assert not _is_thinking_capable_model("gemini-1.5-pro")
