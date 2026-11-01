"""Qwen is an optional OpenAI-compat hop. Defaults stay off Qwen / DeepSeek."""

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
    resolve_openai_compat_base_url,
    resolve_openai_compat_model,
)
from engine.providers import openai_compat


def test_qwen_is_registered_openai_compat():
    spec = get_openai_compat_provider("qwen")
    assert spec is not None
    assert spec.env_key == "QWEN_API_KEY"
    assert spec.base_url == "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    assert spec.base_url_env == "QWEN_BASE_URL"
    assert spec.model_env == "QWEN_MODEL"
    assert spec.default_model == "qwen3.7-flash"
    assert STORY_MODELS["qwen"] == "qwen3.7-flash"
    assert FAST_MODELS["qwen"] == "qwen3.7-flash"
    assert "qwen" in OPENAI_COMPAT_PROVIDERS
    assert "qwen" in READY_PROVIDER_PRIORITY
    assert "qwen" not in FREE_TIER_PROVIDER_PRIORITY


def test_qwen_is_not_a_default_narrator_hop():
    narrator = [a.provider for a in DEFAULT_ROUTING["narrator"].assignments]
    analyst = [a.provider for a in DEFAULT_ROUTING["analyst"].assignments]
    intent = [a.provider for a in DEFAULT_ROUTING["intent"].assignments]
    referee = [a.provider for a in DEFAULT_ROUTING["referee"].assignments]
    assert "qwen" not in narrator
    assert "qwen" not in analyst
    assert "qwen" not in intent
    assert "qwen" not in referee
    assert "deepseek" not in narrator


def test_free_tier_preset_omits_qwen(monkeypatch):
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    routing = build_free_tier_routing()
    providers = [a.provider for a in routing["narrator"].assignments]
    assert "qwen" not in providers


def test_ready_routing_does_not_prefer_qwen_without_key(monkeypatch):
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    routing = build_ready_routing()
    assert routing["narrator"].assignments[0].provider != "qwen"


def test_qwen_structured_output_is_json_object():
    assert resolve_tier("qwen", "qwen3.7-flash") == StructuredOutputTier.JSON_OBJECT


def test_qwen_base_url_and_model_are_configurable(monkeypatch):
    spec = get_openai_compat_provider("qwen")
    assert resolve_openai_compat_base_url(spec) == spec.base_url

    def _keys(name):
        values = {
            "QWEN_BASE_URL": "https://ws.eu-central-1.maas.aliyuncs.com/compatible-mode/v1/",
            "QWEN_MODEL": "qwen3.7-plus",
        }
        return values.get(name)

    monkeypatch.setattr("engine.keys.get_key", _keys)
    assert (
        resolve_openai_compat_base_url(spec)
        == "https://ws.eu-central-1.maas.aliyuncs.com/compatible-mode/v1"
    )
    assert resolve_openai_compat_model(spec) == "qwen3.7-plus"
    assert resolve_openai_compat_model(spec, "qwen3.7-flash") == "qwen3.7-flash"


def test_qwen_thinking_defaults_disabled():
    params: dict = {}
    openai_compat._apply_qwen_thinking(params, provider="qwen", kwargs={})
    assert params["extra_body"]["enable_thinking"] is False

    enabled: dict = {}
    openai_compat._apply_qwen_thinking(
        enabled, provider="qwen", kwargs={"enable_thinking": True}
    )
    assert enabled["extra_body"]["enable_thinking"] is True

    other: dict = {}
    openai_compat._apply_qwen_thinking(other, provider="deepseek", kwargs={})
    assert "extra_body" not in other


def test_openai_image_parts_normalize_urls_and_dicts():
    parts = openai_compat.normalize_openai_image_parts(
        [
            "data:image/jpeg;base64,abc",
            {"url": "https://example.com/scene.png"},
            {"image_url": {"url": "https://example.com/ref.webp"}},
            "",
        ]
    )
    assert [p["image_url"]["url"] for p in parts] == [
        "data:image/jpeg;base64,abc",
        "https://example.com/scene.png",
        "https://example.com/ref.webp",
    ]


def test_qwen_ask_uses_images_disables_thinking_and_hides_key(monkeypatch):
    captured: dict = {}

    class Usage:
        prompt_tokens = 9
        completion_tokens = 3
        prompt_tokens_details = None

    class FakeMessage:
        content = "A lantern hangs over the bar."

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

    content, p_tok, c_tok, _status = openai_compat.ask(
        "Describe the important details in this image.",
        "You are a fictional world narrator.",
        provider="qwen",
        model="qwen3.7-flash",
        api_key="sk-secret-must-not-appear",
        max_tokens=32,
        images=["data:image/jpeg;base64,abc"],
    )
    assert content == "A lantern hangs over the bar."
    assert p_tok == 9
    assert c_tok == 3
    assert captured["extra_body"]["enable_thinking"] is False
    user = captured["messages"][-1]["content"]
    assert isinstance(user, list)
    assert user[0] == {"type": "text", "text": "Describe the important details in this image."}
    assert user[1]["type"] == "image_url"
    assert user[1]["image_url"]["url"] == "data:image/jpeg;base64,abc"
    assert "sk-secret-must-not-appear" not in str(captured)


def test_qwen_ask_maps_http_errors(monkeypatch):
    class QuotaError(Exception):
        status_code = 429

        def __str__(self):
            return "Rate limit exceeded"

    class FakeCompletions:
        @staticmethod
        def create(**kwargs):
            raise QuotaError()

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(openai_compat, "_build_client", lambda spec, key: FakeClient())
    content, p_tok, c_tok, status = openai_compat.ask(
        "hi",
        provider="qwen",
        api_key="sk-test",
    )
    assert content.startswith("API Error:")
    assert "Rate limit" in content
    assert p_tok == 0
    assert c_tok == 0
    assert status == ""


def test_connection_helper_exists():
    from engine.provider_tests import test_qwen

    assert callable(test_qwen)
