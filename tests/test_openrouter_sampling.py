from engine.engine_openai_compat import _apply_provider_sampling_params


def test_openrouter_maps_repetition_penalty():
    params: dict = {}
    _apply_provider_sampling_params(
        params,
        provider="openrouter",
        repetition_penalty=1.08,
    )
    assert params == {"repetition_penalty": 1.08}
    assert "frequency_penalty" not in params


def test_openrouter_maps_frequency_to_repetition():
    params: dict = {}
    _apply_provider_sampling_params(
        params,
        provider="openrouter",
        frequency_penalty=0.4,
    )
    assert params["repetition_penalty"] == 0.4


def test_openai_uses_frequency_penalty():
    params: dict = {}
    _apply_provider_sampling_params(
        params,
        provider="openai",
        frequency_penalty=0.3,
        presence_penalty=0.1,
    )
    assert params == {"frequency_penalty": 0.3, "presence_penalty": 0.1}
