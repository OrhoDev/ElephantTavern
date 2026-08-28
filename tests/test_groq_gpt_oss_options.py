from engine.engine_groq import _apply_gpt_oss_options, _is_gpt_oss_model


def test_gpt_oss_detection():
    assert _is_gpt_oss_model("openai/gpt-oss-120b")
    assert _is_gpt_oss_model("openai/gpt-oss-20b")
    assert not _is_gpt_oss_model("llama-3.3-70b-versatile")


def test_gpt_oss_options_disable_reasoning_in_content_path():
    payload = {"model": "openai/gpt-oss-120b"}
    _apply_gpt_oss_options(payload, "openai/gpt-oss-120b")
    assert payload["include_reasoning"] is False
    assert payload["reasoning_effort"] == "low"

    medium = {"model": "openai/gpt-oss-120b"}
    _apply_gpt_oss_options(medium, "openai/gpt-oss-120b", reasoning_effort="medium")
    assert medium["reasoning_effort"] == "medium"

    other = {"model": "llama-3.1-8b-instant"}
    _apply_gpt_oss_options(other, "llama-3.1-8b-instant")
    assert "include_reasoning" not in other
