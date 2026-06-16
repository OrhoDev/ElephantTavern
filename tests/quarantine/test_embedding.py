"""Pluggable embedding providers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from engine.embedding import (
    embed_text,
    probe_embedder,
    resolve_embedding_settings,
)


def test_resolve_auto_prefers_openai_when_key_set(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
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
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings({"rag": {}})
    assert s.provider == "gemini"
    assert s.model == "gemini-embedding-001"


def test_legacy_gemini_embed_model_remapped():
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings({"rag": {"embedding_provider": "gemini", "embedding_model": "text-embedding-004"}})
    assert s.model == "gemini-embedding-001"


def test_nomic_embed_model_forces_ollama_even_with_gemini_key():
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "auto", "embedding_model": "nomic-embed-text"}}
        )
    assert s.provider == "ollama"
    assert s.model == "nomic-embed-text"


def test_gemini_auto_ignores_ollama_model_string():
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "auto", "embedding_model": "mxbai-embed-large"}}
        )
    assert s.provider == "ollama"
    assert s.model == "mxbai-embed-large"


def test_gemini_provider_remaps_ollama_model_to_gemini_default():
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "gemini", "embedding_model": "nomic-embed-text"}}
        )
    assert s.provider == "ollama"
    assert s.model == "nomic-embed-text"


@patch("engine.embedding._embed_openai")
def test_embed_text_delegates_openai(mock_openai):
    mock_openai.return_value = [0.1, 0.2]
    cfg = {"rag": {"embedding_provider": "openai", "embedding_model": "text-embedding-3-small"}}
    with patch("engine.embedding.get_key", return_value="sk-test"):
        out = embed_text("hello world", cfg)
    assert out == [0.1, 0.2]
    mock_openai.assert_called_once()


def test_probe_embedder_openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert probe_embedder({"rag": {}}) is True


def test_lane_r_no_embed_on_lexical_hit():
    """Semantic path not taken - no embedding calls when lexical matches."""
    from engine.referenced_entities import ReferencedEntityIndex, build_referenced_entities_block

    state = MagicMock()
    state.characters = {"gojo": {"name": "Gojo Satoru", "appearance": "White hair."}}
    state.techniques = {}
    state.items_catalog = {}
    state.world_rules = {}
    state.retriever = None
    idx = ReferencedEntityIndex.build(state)
    state.referenced_entity_index = idx

    with patch("engine.referenced_entities.embed_text") as mock_embed:
        context = {
            "state_manager": state,
            "characters": [{"name": "Yuji Itadori"}],
            "systems": {"referenced_entities": True, "referenced_entities_semantic": True},
            "token_economy": {},
        }
        build_referenced_entities_block(context, "We need Gojo Satoru.")
        mock_embed.assert_not_called()
