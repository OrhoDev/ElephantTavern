"""Ready-routing: configured providers jump to hop 0."""

from engine.model_config import build_free_tier_routing, build_ready_routing
from engine.openai_compat_config import FREE_TIER_PROVIDER_PRIORITY, STORY_MODELS, FAST_MODELS


def _no_ollama(monkeypatch):
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )


def _only_openrouter(monkeypatch):
    _no_ollama(monkeypatch)

    def fake_key(name):
        return "sk-or-test" if name == "OPENROUTER_API_KEY" else None

    monkeypatch.setattr("engine.keys.get_key", fake_key)


def test_ready_routing_openrouter_only_is_hop_zero(monkeypatch):
    _only_openrouter(monkeypatch)
    routing = build_ready_routing(prefer="openrouter")
    narrator = routing["narrator"].assignments
    assert narrator[0].provider == "openrouter"
    assert narrator[0].model == STORY_MODELS["openrouter"]
    assert narrator[0].model == "google/gemma-4-31b-it:free"
    fast = routing["classifier"].assignments[0]
    assert fast.provider == "openrouter"
    assert fast.model == FAST_MODELS["openrouter"]
    assert "gemma-4" in fast.model or fast.model.endswith(":free")
    assert "cerebras" not in [a.provider for a in narrator[:1]]


def test_ready_routing_structured_prefers_groq_over_openrouter(monkeypatch):
    _no_ollama(monkeypatch)

    def fake_key(name):
        if name in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY"):
            return "sk-test"
        return None

    monkeypatch.setattr("engine.keys.get_key", fake_key)
    routing = build_ready_routing(prefer="openrouter")
    assert routing["narrator"].assignments[0].provider == "openrouter"
    assert routing["analyst"].assignments[0].provider == "groq"
    assert routing["classifier"].assignments[0].provider == "groq"


def test_free_tier_reorders_configured_openrouter_first(monkeypatch):
    _only_openrouter(monkeypatch)
    routing = build_free_tier_routing()
    assert routing["narrator"].assignments[0].provider == "openrouter"
    providers = [a.provider for a in routing["narrator"].assignments]
    assert providers[0] == "openrouter"
    assert "cerebras" in providers
    assert providers.index("openrouter") < providers.index("cerebras")


def test_free_tier_default_order_without_keys(monkeypatch):
    _no_ollama(monkeypatch)
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    routing = build_free_tier_routing()
    providers = [a.provider for a in routing["narrator"].assignments]
    assert providers[: len(FREE_TIER_PROVIDER_PRIORITY)] == list(FREE_TIER_PROVIDER_PRIORITY)
