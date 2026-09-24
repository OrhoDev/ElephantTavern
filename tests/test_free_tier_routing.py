"""Free-tier routing preset tests."""

from engine.openai_compat_config import FREE_TIER_PROVIDER_PRIORITY
from engine.model_config import build_free_tier_routing


def test_free_tier_priority_order(monkeypatch):
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    routing = build_free_tier_routing()
    narrator = routing["narrator"].assignments
    providers = [a.provider for a in narrator]
    assert providers[: len(FREE_TIER_PROVIDER_PRIORITY)] == list(FREE_TIER_PROVIDER_PRIORITY)


def test_free_tier_classifier_uses_fast_models(monkeypatch):
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    routing = build_free_tier_routing()
    primary = routing["classifier"].primary()
    assert primary.provider in FREE_TIER_PROVIDER_PRIORITY
    assert primary.max_tokens <= 200
    assert primary.temperature == 0.0
