"""Local Ollama routing-mode overlay and the routed model reaching the Ollama request."""

from unittest.mock import MagicMock, patch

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


def test_recorded_prompt_only_local_is_not_a_schema_hop(monkeypatch):
    from engine.llm_router.capabilities import StructuredOutputTier, resolve_tier
    from engine.providers.local_openai import _schema_payload

    def _row(mode: str):
        return {
            "ready": True,
            "provider": "local_openai",
            "model": "local-model",
            "schema_mode": mode,
        }

    monkeypatch.setattr("engine.local_state.acceptance", lambda: _row("prompt_only"))
    assert resolve_tier("local_openai", "local-model") is StructuredOutputTier.PROMPT_ONLY
    assert _schema_payload({"type": "object"}, "local-model") == {}

    monkeypatch.setattr(
        "engine.local_state.acceptance",
        lambda: {
            "ready": True,
            "provider": "local_openai",
            "model": "local-model",
            "schema_ok": True,
        },
    )
    assert resolve_tier("local_openai", "local-model") is StructuredOutputTier.JSON_SCHEMA_STRICT

    monkeypatch.setattr("engine.local_state.acceptance", lambda: _row("json_schema"))
    assert resolve_tier("local_openai", "local-model") is StructuredOutputTier.JSON_SCHEMA_STRICT
    assert "response_format" in _schema_payload({"type": "object"}, "local-model")


def test_ollama_uses_routed_model():
    from engine import engine_local

    with patch.object(engine_local, "_do_ollama_request") as mock_req:
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "response": "ok",
            "prompt_eval_count": 1,
            "eval_count": 1,
        }
        mock_req.return_value = mock_resp
        engine_local.ask("hi", model="llama3.2:3b")
        payload = mock_req.call_args[0][0]
        assert payload.get("model") == "llama3.2:3b"
