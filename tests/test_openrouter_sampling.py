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


def test_openrouter_ask_sends_repetition_penalty_in_extra_body(monkeypatch):
    from engine.providers import openai_compat

    captured = {}

    class _Usage:
        prompt_tokens = 1
        completion_tokens = 1

    class _Msg:
        content = "ok"

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]
        usage = _Usage()

    class _Completions:
        def create(self, **params):
            captured.update(params)
            return _Resp()

    class _Chat:
        completions = _Completions()

    class _Client:
        chat = _Chat()

    spec = type(
        "Spec",
        (),
        {
            "env_key": "OPENROUTER_API_KEY",
            "default_model": "m",
            "base_url": "https://openrouter.ai/api/v1",
            "extra_headers": {},
        },
    )()
    monkeypatch.setattr(openai_compat, "_resolve_key", lambda *a, **k: (spec, None))
    monkeypatch.setattr(openai_compat, "_build_client", lambda *a, **k: _Client())
    monkeypatch.setattr(openai_compat, "get_key", lambda *a, **k: "k")
    openai_compat.ask("hi", provider="openrouter", repetition_penalty=1.05)
    assert captured["extra_body"]["repetition_penalty"] == 1.05
    assert "repetition_penalty" not in captured


def test_openrouter_sync_stashes_repetition_penalty_in_extra_body():
    from engine.engine_openai_compat import _stash_openrouter_repetition_penalty

    params = {"model": "m", "repetition_penalty": 1.05}
    _stash_openrouter_repetition_penalty(params)
    assert "repetition_penalty" not in params
    assert params["extra_body"]["repetition_penalty"] == 1.05


def test_openai_uses_frequency_penalty():
    params: dict = {}
    _apply_provider_sampling_params(
        params,
        provider="openai",
        frequency_penalty=0.3,
        presence_penalty=0.1,
    )
    assert params == {"frequency_penalty": 0.3, "presence_penalty": 0.1}
