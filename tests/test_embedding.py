"""Pluggable embedding providers and the embedding health endpoint."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import api as api_mod
from engine.embedding import (
    cached_embedding,
    embed_text,
    probe_embedder,
    resolve_embedding_settings,
    scoped_embedding_cache,
)


def test_resolve_auto_prefers_openai_when_key_set(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.bundled_model_ready", return_value=False),
    ):
        s = resolve_embedding_settings({"rag": {"embedding_provider": "auto"}})
    assert s.provider == "openai"


def test_load_embedding_config_migrates_legacy_gemini_model():
    from engine.model_config import EmbeddingConfig, load_embedding_config, save_embedding_config

    save_embedding_config(EmbeddingConfig("gemini", "text-embedding-004", 768))
    loaded = load_embedding_config()
    assert loaded.embedding_model == "gemini-embedding-001"


def test_resolve_explicit_ollama():
    s = resolve_embedding_settings({"rag": {"embedding_provider": "ollama", "embedding_model": "mxbai-embed-large"}})
    assert s.provider == "ollama"
    assert s.model == "mxbai-embed-large"


def test_resolve_global_embedding_when_world_unset():
    from engine.model_config import EmbeddingConfig, save_embedding_config

    save_embedding_config(EmbeddingConfig("gemini", "gemini-embedding-001", 768))
    with (
        patch("engine.embedding.get_key", return_value="gem-key"),
        patch("engine.embedding.bundled_model_ready", return_value=False),
    ):
        s = resolve_embedding_settings({"rag": {}})
    assert s.provider == "gemini"
    assert s.model == "gemini-embedding-001"


def test_legacy_gemini_embed_model_remapped():
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings({"rag": {"embedding_provider": "gemini", "embedding_model": "text-embedding-004"}})
    assert s.model == "gemini-embedding-001"


@patch("engine.embedding._embed_openai")
def test_embed_text_delegates_openai(mock_openai):
    mock_openai.return_value = [0.1, 0.2]
    cfg = {"rag": {"embedding_provider": "openai", "embedding_model": "text-embedding-3-small"}}
    with patch("engine.embedding.get_key", return_value="sk-test"):
        out = embed_text("hello world", cfg)
    assert out == [0.1, 0.2]
    mock_openai.assert_called_once()


def test_probe_embedder_openai_key(monkeypatch):
    from engine.embedding import reset_embed_probe_cache

    reset_embed_probe_cache()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch(
            "engine.embedding.embed_text_with_meta",
            return_value=([0.1] * 768, "openai:text-embedding-3-small"),
        ),
    ):
        assert probe_embedder({"rag": {}}) is True


def test_probe_embedder_false_when_embed_fails():
    from engine.embedding import reset_embed_probe_cache

    reset_embed_probe_cache()
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.get_key", return_value="gem-key"),
        patch("engine.embedding.embed_text_with_meta", return_value=(None, "gemini:gemini-embedding-001")),
    ):
        assert probe_embedder({"rag": {"embedding_provider": "gemini"}}) is False


def test_lane_r_no_embed_on_lexical_hit():
    """Semantic path not taken - no embedding calls when lexical matches."""
    from engine.referenced_entities import ReferencedEntityIndex, build_referenced_entities_block

    state = MagicMock()
    state.characters = {"mira_ashford": {"name": "Mira Ashford", "appearance": "Short dark hair."}}
    state.techniques = {}
    state.items_catalog = {}
    state.world_rules = {}
    state.retriever = None
    idx = ReferencedEntityIndex.build(state)
    state.referenced_entity_index = idx

    with patch("engine.referenced_entities.embed_text") as mock_embed:
        context = {
            "state_manager": state,
            "characters": [{"name": "Jordan Reed"}],
            "systems": {"referenced_entities": True, "referenced_entities_semantic": True},
            "token_economy": {},
        }
        build_referenced_entities_block(context, "We need Mira Ashford.")
        mock_embed.assert_not_called()


def test_cached_embedding_does_not_call_the_embedder():
    with patch("engine.embedding._embed_with_settings", side_effect=AssertionError("embed")):
        assert cached_embedding("a cold query") is None
        with scoped_embedding_cache():
            from engine.embedding import _scoped_embed_cache

            settings = resolve_embedding_settings(None)
            _scoped_embed_cache.get()[(settings.model_key, "query", "a cold query")] = ([0.25, 0.5], "cached")
            assert cached_embedding("a cold query") == [0.25, 0.5]


def _client():
    return TestClient(api_mod.app)


def test_embedding_health_endpoint_shallow(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with (
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
    ):
        r = _client().get("/api/settings/embedding/health")
    assert r.status_code == 200
    data = r.json()
    assert data["provider"] == "openai"
    assert data["available"] is True
    assert data["deep"] is False
    assert "expected_dimensions" in data
    assert data["chain"][0].startswith("openai:")


@patch("engine.embedding.embed_text_with_meta")
def test_embedding_health_endpoint_deep(mock_embed, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    mock_embed.return_value = ([0.1] * 768, "openai:text-embedding-3-small")
    with patch("engine.embedding._cached_ollama_reachable", return_value=False):
        r = _client().get("/api/settings/embedding/health?deep=1")
    assert r.status_code == 200
    data = r.json()
    assert data["deep"] is True
    assert data["probe_ok"] is True
    assert data["dimensions"] == 768
    mock_embed.assert_called()
