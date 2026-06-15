from engine.llm_router import estimate_prompt_tokens, estimate_token_count, set_last_stream_usage


def test_estimate_prompt_tokens_includes_system_and_prompt():
    p = estimate_prompt_tokens("user turn body", "system kernel", {"input": "ex in", "output": "ex out"})
    assert p >= 5


def test_stream_usage_helpers():
    set_last_stream_usage(1200, 45)
    from engine.llm_router import get_last_stream_usage

    assert get_last_stream_usage() == (1200, 45)
    assert estimate_token_count("abcd") == 1
