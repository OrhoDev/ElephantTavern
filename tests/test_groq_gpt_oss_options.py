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


def test_gpt_oss_bumps_short_max_tokens():
    payload = {"model": "openai/gpt-oss-20b", "max_tokens": 100}
    _apply_gpt_oss_options(payload, "openai/gpt-oss-20b")
    assert payload["max_tokens"] == 256

    plenty = {"model": "openai/gpt-oss-20b", "max_tokens": 400}
    _apply_gpt_oss_options(plenty, "openai/gpt-oss-20b")
    assert plenty["max_tokens"] == 400

    other = {"model": "llama-3.1-8b-instant", "max_tokens": 100}
    _apply_gpt_oss_options(other, "llama-3.1-8b-instant")
    assert other["max_tokens"] == 100


def test_message_text_uses_content_only():
    from engine.engine_groq import _message_text_from_choice, _visible_completion_text

    assert _message_text_from_choice({"content": "yes", "reasoning": "hidden"}) == "yes"
    assert _message_text_from_choice({"content": "  ", "reasoning": "no"}) == ""
    assert _message_text_from_choice({"content": "", "reasoning_content": "maybe"}) == ""
    assert _message_text_from_choice({"reasoning_content": "scratchpad only"}) == ""
    assert _message_text_from_choice(None) == ""
    assert _visible_completion_text({"content": "line", "reasoning": "think"}) == "line"
    assert _visible_completion_text({"content": None, "reasoning_content": "think"}) == ""
