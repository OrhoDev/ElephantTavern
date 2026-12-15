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
    assert narrator[0].model == "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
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


def test_unsaved_tasks_follow_configured_keys(monkeypatch):
    """A fresh model_config must not narrate the anthropic-first default."""
    from engine.model_config import DEFAULT_ROUTING, get_routing_config

    _only_openrouter(monkeypatch)
    monkeypatch.setattr("engine.model_config._READY_CACHE", None)
    monkeypatch.setattr("engine.model_config.load_routing_mode", lambda: "cloud")
    monkeypatch.setattr("engine.model_config._saved_model_tasks", lambda: set())
    monkeypatch.setattr(
        "engine.model_config._load_stored_routing_config",
        lambda: dict(DEFAULT_ROUTING),
    )
    live = get_routing_config()
    assert live["narrator"].assignments[0].provider == "openrouter"
    assert live["analyst"].assignments[0].provider == "openrouter"
    assert DEFAULT_ROUTING["narrator"].assignments[0].provider == "anthropic"


def test_saved_narrator_is_not_replaced(monkeypatch):
    from engine.model_config import (
        DEFAULT_ROUTING,
        FallbackChain,
        ModelAssignment,
        get_routing_config,
    )

    _only_openrouter(monkeypatch)
    monkeypatch.setattr("engine.model_config._READY_CACHE", None)
    monkeypatch.setattr("engine.model_config.load_routing_mode", lambda: "cloud")
    monkeypatch.setattr("engine.model_config._saved_model_tasks", lambda: {"narrator"})
    stored = dict(DEFAULT_ROUTING)
    stored["narrator"] = FallbackChain([
        ModelAssignment("deepseek", "deepseek-flash", max_tokens=0, temperature=0.8),
    ])
    monkeypatch.setattr(
        "engine.model_config._load_stored_routing_config",
        lambda: stored,
    )
    live = get_routing_config()
    assert live["narrator"].primary().provider == "deepseek"
    assert live["analyst"].assignments[0].provider == "openrouter"


def test_routing_lookup_does_not_reprobe_ollama(monkeypatch):
    """A warm ready-routing cache must not pay the Ollama timeout again."""
    from engine.model_config import DEFAULT_ROUTING, get_routing_config

    calls = {"n": 0}

    def fake_probe(**_k):
        calls["n"] += 1
        return {"ok": False, "models": []}

    _only_openrouter(monkeypatch)
    monkeypatch.setattr("engine.local_backends.probe_ollama", fake_probe)
    monkeypatch.setattr("engine.model_config._READY_CACHE", None)
    monkeypatch.setattr("engine.model_config.load_routing_mode", lambda: "cloud")
    monkeypatch.setattr(
        "engine.model_config._saved_model_tasks",
        lambda: {"narrator", "analyst"},
    )
    monkeypatch.setattr(
        "engine.model_config._load_stored_routing_config",
        lambda: dict(DEFAULT_ROUTING),
    )
    get_routing_config()
    probed_on_fill = calls["n"]
    get_routing_config()
    assert probed_on_fill == 1
    assert calls["n"] == probed_on_fill


def test_routing_build_probes_ollama_once_and_uses_installed_tag(monkeypatch):
    calls = {"n": 0}

    def fake_probe(**_k):
        calls["n"] += 1
        return {"ok": True, "models": ["installed-tag:latest"]}

    monkeypatch.setattr("engine.local_backends.probe_ollama", fake_probe)
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    routing = build_ready_routing()
    assert calls["n"] == 1
    ollama = [a for a in routing["narrator"].assignments if a.provider == "ollama"]
    assert ollama
    assert ollama[0].model == "installed-tag:latest"
    calls["n"] = 0
    build_free_tier_routing(prefer="groq")
    assert calls["n"] == 1


def test_free_tier_default_order_without_keys(monkeypatch):
    _no_ollama(monkeypatch)
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    routing = build_free_tier_routing()
    providers = [a.provider for a in routing["narrator"].assignments]
    assert providers[: len(FREE_TIER_PROVIDER_PRIORITY)] == list(FREE_TIER_PROVIDER_PRIORITY)


def test_unpaid_keys_follow_deepseek_and_openrouter_has_a_fallback(monkeypatch):
    _no_ollama(monkeypatch)

    def fake_key(name):
        if name in ("OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "MISTRAL_API_KEY"):
            return "sk-test"
        return None

    monkeypatch.setattr("engine.keys.get_key", fake_key)
    routing = build_ready_routing()
    narrator = routing["narrator"].assignments
    providers = [a.provider for a in narrator]
    assert providers.index("deepseek") < providers.index("openrouter")
    assert providers.index("openrouter") < providers.index("mistral")
    hop = next(a for a in narrator if a.provider == "openrouter")
    assert hop.model == STORY_MODELS["openrouter"]
    assert any(slug.endswith(":free") and slug != hop.model for slug in hop.or_model_route)
    analyst = [a.provider for a in routing["analyst"].assignments]
    assert analyst.index("deepseek") < analyst.index("mistral")
