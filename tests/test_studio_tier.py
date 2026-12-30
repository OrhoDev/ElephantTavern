"""Studio's writer asks whichever provider the player picked, not only Groq or Ollama."""

import pytest

from engine.model_config import FallbackChain, ModelAssignment
from engine.studio.studio_analyst import resolve_studio_tier


@pytest.mark.parametrize("provider, usable, tier", [
    ("openrouter", True, "A"), ("deepseek", True, "A"), ("ollama", True, "B"), ("openrouter", False, "C"),
])
def test_the_chosen_provider_decides(monkeypatch, provider, usable, tier):
    chain = FallbackChain([ModelAssignment(provider=provider, model="m", max_tokens=900, temperature=0.2)])
    monkeypatch.setattr("engine.llm_router.get_routing_config", lambda: {"architect": chain})
    monkeypatch.setattr("engine.llm_router._provider_configured", lambda name, _kw: usable and name == provider)
    assert resolve_studio_tier() == tier
