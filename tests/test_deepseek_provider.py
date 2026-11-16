"""DeepSeek is an optional OpenAI-compat hop. Defaults stay on Gemini / Groq / SambaNova."""

from __future__ import annotations

from engine.llm_router.capabilities import StructuredOutputTier, resolve_tier
from engine.model_config import DEFAULT_ROUTING, build_free_tier_routing, build_ready_routing
from engine.openai_compat_config import (
    FAST_MODELS,
    FREE_TIER_PROVIDER_PRIORITY,
    OPENAI_COMPAT_PROVIDERS,
    READY_PROVIDER_PRIORITY,
    STORY_MODELS,
    get_openai_compat_provider,
)
from engine.prompt_prefix_cache import openai_usage_cache_fields
from engine.providers import openai_compat


def test_deepseek_is_registered_openai_compat():
    spec = get_openai_compat_provider("deepseek")
    assert spec is not None
    assert spec.env_key == "DEEPSEEK_API_KEY"
    assert spec.base_url == "https://api.deepseek.com"
    assert spec.default_model == "deepseek-flash"
    assert STORY_MODELS["deepseek"] == "deepseek-flash"
    assert FAST_MODELS["deepseek"] == "deepseek-flash"
    assert "deepseek" in OPENAI_COMPAT_PROVIDERS
    assert "deepseek" in READY_PROVIDER_PRIORITY
    assert "deepseek" not in FREE_TIER_PROVIDER_PRIORITY


def test_deepseek_is_not_a_default_narrator_hop():
    narrator = [a.provider for a in DEFAULT_ROUTING["narrator"].assignments]
    analyst = [a.provider for a in DEFAULT_ROUTING["analyst"].assignments]
    assert "deepseek" not in narrator
    assert "deepseek" not in analyst
    assert "gemini" in narrator
    assert "sambanova" in narrator


def test_free_tier_preset_omits_deepseek(monkeypatch):
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    routing = build_free_tier_routing()
    providers = [a.provider for a in routing["narrator"].assignments]
    assert "deepseek" not in providers


def test_ready_routing_does_not_prefer_deepseek_without_key(monkeypatch):
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    routing = build_ready_routing()
    assert routing["narrator"].assignments[0].provider != "deepseek"


def test_deepseek_structured_output_is_json_object():
    assert resolve_tier("deepseek", "deepseek-flash") == StructuredOutputTier.JSON_OBJECT


def test_deepseek_ask_sends_json_object_not_json_schema(monkeypatch):
    captured: dict = {}

    class Usage:
        prompt_tokens = 3
        completion_tokens = 1
        prompt_tokens_details = None

    class FakeMessage:
        content = '{"changes":[]}'

    class FakeChoice:
        message = FakeMessage()

    class FakeResp:
        choices = [FakeChoice()]
        usage = Usage()

    class FakeCompletions:
        @staticmethod
        def create(**kwargs):
            captured.update(kwargs)
            return FakeResp()

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(openai_compat, "_build_client", lambda spec, key: FakeClient())
    openai_compat.ask(
        "Extract.",
        "You extract JSON.",
        provider="deepseek",
        model="deepseek-flash",
        api_key="sk-test",
        json_schema={"type": "object", "properties": {"changes": {"type": "array"}}},
        json_schema_name="analyst_extraction",
        json_schema_strict=False,
    )
    fmt = captured.get("response_format") or {}
    assert fmt == {"type": "json_object"}


def test_deepseek_thinking_defaults_disabled():
    params: dict = {}
    openai_compat._apply_deepseek_thinking(params, provider="deepseek", kwargs={})
    assert params["extra_body"]["thinking"] == {"type": "disabled"}

    enabled: dict = {}
    openai_compat._apply_deepseek_thinking(
        enabled, provider="deepseek", kwargs={"enable_thinking": True}
    )
    assert enabled["extra_body"]["thinking"] == {"type": "enabled"}

    other: dict = {}
    openai_compat._apply_deepseek_thinking(other, provider="openrouter", kwargs={})
    assert "extra_body" not in other


def test_deepseek_http_payload_flattens_thinking():
    payload = {
        "model": "deepseek-flash",
        "extra_body": {"thinking": {"type": "disabled"}},
    }
    openai_compat._merge_extra_body_into_http_payload(payload)
    assert payload["thinking"] == {"type": "disabled"}
    assert "extra_body" not in payload


def test_deepseek_cache_fields_from_usage_object():
    class Usage:
        prompt_cache_hit_tokens = 80
        prompt_cache_miss_tokens = 20
        prompt_tokens_details = None

    fields = openai_usage_cache_fields(Usage())
    assert fields["cache_read_tokens"] == 80
    assert fields["cache_hit_tokens"] == 80
    assert fields["cache_miss_tokens"] == 20


def test_deepseek_cache_fields_from_stream_dict():
    fields = openai_usage_cache_fields(
        {"prompt_cache_hit_tokens": 12, "prompt_cache_miss_tokens": 4, "prompt_tokens": 16}
    )
    assert fields["cache_hit_tokens"] == 12
    assert fields["cache_miss_tokens"] == 4


def test_deepseek_ask_disables_thinking_and_does_not_echo_key(monkeypatch):
    captured: dict = {}

    class Usage:
        prompt_tokens = 11
        completion_tokens = 4
        prompt_cache_hit_tokens = 7
        prompt_cache_miss_tokens = 4
        prompt_tokens_details = None

    class FakeMessage:
        content = "The tavern is loud."

    class FakeChoice:
        message = FakeMessage()

    class FakeResp:
        choices = [FakeChoice()]
        usage = Usage()

    class FakeCompletions:
        @staticmethod
        def create(**kwargs):
            captured.update(kwargs)
            return FakeResp()

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(openai_compat, "_build_client", lambda spec, key: FakeClient())

    content, p_tok, c_tok, status = openai_compat.ask(
        "Describe a busy tavern.",
        "You are a fictional world narrator.",
        provider="deepseek",
        model="deepseek-flash",
        api_key="sk-secret-must-not-appear",
        max_tokens=32,
    )
    assert content == "The tavern is loud."
    assert p_tok == 11
    assert c_tok == 4
    assert captured["extra_body"]["thinking"]["type"] == "disabled"
    assert "sk-secret-must-not-appear" not in str(captured)
    assert '"cache_hit_tokens": 7' in status
    assert '"cache_miss_tokens": 4' in status


def test_compat_messages_keep_stable_prefix_and_omit_empty_system():
    messages = openai_compat._build_messages(
        "ignored",
        "",
        prompt_stable="WORLD CAST HISTORY\n",
        prompt_volatile="<turn_frame>act</turn_frame>",
        enable_prefix_cache=True,
    )
    assert messages[0]["role"] == "user"
    assert messages[0]["content"].startswith("WORLD CAST HISTORY\n")
    assert messages[0]["content"].endswith("<turn_frame>act</turn_frame>")
    assert not any(m["role"] == "system" for m in messages)

    with_sys = openai_compat._build_messages(
        "ignored",
        "You are a fictional world narrator.",
        prompt_stable="STABLE\n",
        prompt_volatile="<turn_frame>v2</turn_frame>",
    )
    assert with_sys[0] == {"role": "system", "content": "You are a fictional world narrator."}
    assert with_sys[1]["content"] == "STABLE\n<turn_frame>v2</turn_frame>"


def test_connection_helper_exists():
    from engine.provider_tests import test_deepseek

    assert callable(test_deepseek)
