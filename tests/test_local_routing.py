"""Local Ollama routing-mode overlay."""

from engine.model_config import (
    DEFAULT_ROUTING,
    ROUTING_MODE_CLOUD,
    ROUTING_MODE_LOCAL,
    build_local_routing,
    effective_embedding_config,
    get_routing_config,
    get_stored_routing_config,
    load_routing_mode,
    save_routing_mode,
)


def test_local_routing_is_ollama_only():
    routing = build_local_routing()
    for task, chain in routing.items():
        assert chain.assignments, task
        assert all(a.provider == "ollama" for a in chain.assignments), task
    assert routing["narrator"].primary().model == "llama3.1:8b"
    assert routing["classifier"].primary().model == "llama3.2:3b"
    assert routing["embedder"].primary().model == "nomic-embed-text"


def test_local_mode_overlays_without_rewriting_stored(monkeypatch):
    monkeypatch.setattr(
        "engine.model_config._load_stored_routing_config",
        lambda: dict(DEFAULT_ROUTING),
    )
    monkeypatch.setattr("engine.model_config.load_routing_mode", lambda: ROUTING_MODE_LOCAL)
    live = get_routing_config()
    stored = get_stored_routing_config()
    assert live["narrator"].primary().provider == "ollama"
    assert stored["narrator"].primary().provider == DEFAULT_ROUTING["narrator"].primary().provider


def test_save_and_load_routing_mode():
    previous = load_routing_mode()
    try:
        assert save_routing_mode("local") == ROUTING_MODE_LOCAL
        assert load_routing_mode() == ROUTING_MODE_LOCAL
        assert effective_embedding_config().embedding_provider in ("bundled", "ollama")
        assert save_routing_mode("cloud") == ROUTING_MODE_CLOUD
        assert load_routing_mode() == ROUTING_MODE_CLOUD
    finally:
        save_routing_mode(previous)
