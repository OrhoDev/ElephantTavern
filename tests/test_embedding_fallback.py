"""Embedding provider auto-fallback when Ollama is down or a cloud API errors."""

from __future__ import annotations

from unittest.mock import patch

from engine.embedding import (
    embed_text,
    embed_text_with_meta,
    embedding_attempt_chain,
    resolve_embedding_settings,
)

def test_auto_nomic_uses_gemini_when_ollama_down(monkeypatch):
    import engine.embedding as emb

    monkeypatch.setattr(emb, "_ollama_probe_until", 0.0)
    monkeypatch.setattr(emb, "_ollama_probe_ok", False)
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch("engine.embedding.get_key", side_effect=lambda name: "gem-key" if name == "GEMINI_API_KEY" else None),
    ):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "auto", "embedding_model": "nomic-embed-text"}}
        )
    assert s.provider == "gemini"
    assert s.model == "gemini-embedding-001"


def test_auto_nomic_keeps_ollama_when_reachable():
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=True),
        patch("engine.embedding.bundled_model_ready", return_value=False),
    ):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "auto", "embedding_model": "nomic-embed-text"}}
        )
    assert s.provider == "ollama"
    assert s.model == "nomic-embed-text"


def test_explicit_ollama_does_not_silently_switch_to_gemini():
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.get_key", return_value="gem-key"),
    ):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "ollama", "embedding_model": "nomic-embed-text"}}
        )
    assert s.provider == "ollama"


def test_explicit_gemini_remaps_nomic_model_id():
    with patch("engine.embedding.get_key", return_value="gem-key"):
        s = resolve_embedding_settings(
            {"rag": {"embedding_provider": "gemini", "embedding_model": "nomic-embed-text"}}
        )
    assert s.provider == "gemini"
    assert s.model == "gemini-embedding-001"


@patch("engine.embedding._embed_gemini", return_value=[0.1] * 8)
def test_embed_text_uses_gemini_after_auto_fallback(mock_gemini):
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch("engine.embedding.get_key", side_effect=lambda name: "gem-key" if name == "GEMINI_API_KEY" else None),
    ):
        out = embed_text("watchword cinder-nine", {"rag": {"embedding_provider": "auto"}})
    assert out == [0.1] * 8
    mock_gemini.assert_called_once()


def test_runtime_fallback_gemini_to_openai():
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch(
            "engine.embedding.get_key",
            side_effect=lambda name: "key" if name in ("GEMINI_API_KEY", "OPENAI_API_KEY") else None,
        ),
        patch("engine.embedding._embed_gemini", return_value=None),
        patch("engine.embedding._embed_openai", return_value=[0.2] * 768),
    ):
        vec, key = embed_text_with_meta(
            "watchword cinder-nine",
            {"rag": {"embedding_provider": "gemini"}},
        )
    assert vec == [0.2] * 768
    assert key == "openai:text-embedding-3-small"


def test_runtime_fallback_openai_to_gemini():
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch(
            "engine.embedding.get_key",
            side_effect=lambda name: "key" if name in ("GEMINI_API_KEY", "OPENAI_API_KEY") else None,
        ),
        patch("engine.embedding._embed_openai", return_value=None),
        patch("engine.embedding._embed_gemini", return_value=[0.3] * 768),
    ):
        vec, key = embed_text_with_meta(
            "watchword cinder-nine",
            {"rag": {"embedding_provider": "openai"}},
        )
    assert vec == [0.3] * 768
    assert key == "gemini:gemini-embedding-001"


def test_explicit_ollama_falls_back_to_cloud_when_local_fails():
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=True),
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch(
            "engine.embedding.get_key",
            side_effect=lambda name: "key" if name == "OPENAI_API_KEY" else None,
        ),
        patch("engine.embedding._embed_ollama", return_value=None),
        patch("engine.embedding._embed_openai", return_value=[0.4] * 768),
    ):
        vec, key = embed_text_with_meta(
            "watchword cinder-nine",
            {"rag": {"embedding_provider": "ollama", "embedding_model": "nomic-embed-text"}},
        )
    assert vec == [0.4] * 768
    assert key == "openai:text-embedding-3-small"


def test_attempt_chain_auto_order():
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch(
            "engine.embedding.get_key",
            side_effect=lambda name: "key" if name in ("GEMINI_API_KEY", "OPENAI_API_KEY") else None,
        ),
    ):
        chain = embedding_attempt_chain({"rag": {"embedding_provider": "auto"}})
    assert [s.provider for s in chain] == ["openai", "gemini", "ollama"]


def test_probe_embedder_uses_live_embed_not_key_presence():
    from engine.embedding import probe_embedder, reset_embed_probe_cache

    reset_embed_probe_cache()
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.get_key", return_value="gem-key"),
        patch("engine.embedding.embed_text_with_meta", return_value=(None, "gemini:gemini-embedding-001")),
    ):
        assert probe_embedder({"rag": {"embedding_provider": "gemini"}}) is False


def test_embed_and_store_writes_vec_when_dim_matches(fresh_db):
    from engine.embedding import SQLITE_VEC_DIM
    from engine.memory.retrieval import _embed_and_store_event
    from engine.memory_store import get_db_connection, log_event

    eid = int(log_event(42, 1, "turn", "The watchword is cinder-nine."))
    fake = [0.01] * SQLITE_VEC_DIM
    with patch(
        "engine.memory.retrieval.embed_text_with_meta",
        return_value=(fake, "gemini:gemini-embedding-001"),
    ):
        _embed_and_store_event(eid, "The watchword is cinder-nine.")
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT model FROM event_embeddings WHERE event_id = ?",
            (eid,),
        ).fetchone()
        vec_n = conn.execute("SELECT COUNT(*) AS n FROM event_vec").fetchone()["n"]
    finally:
        conn.close()
    assert row is not None
    assert row["model"] == "gemini:gemini-embedding-001"
    assert int(vec_n) == 1


def test_replaced_event_embed_does_not_warn(caplog):
    import logging
    import sqlite3

    from engine.memory import retrieval_semantic as sem

    class _Cursor:
        def fetchone(self):
            return None

    class _Conn:
        def execute(self, sql, params=None):
            if "INSERT" in str(sql):
                raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")
            return _Cursor()

        def commit(self):
            return None

        def rollback(self):
            return None

        def close(self):
            return None

    with (
        patch.object(sem, "_SQLITE_VEC_AVAILABLE", True),
        patch.object(sem, "_event_type_for_id", return_value="turn"),
        patch.object(sem, "get_db_connection", return_value=_Conn()),
        patch(
            "engine.memory.retrieval.embed_text_with_meta",
            return_value=([0.1, 0.2], "test-model"),
        ),
        caplog.at_level(logging.WARNING, logger="engine.memory.retrieval"),
    ):
        sem._embed_and_store_event(1, "Jordan asked about the toll.")

    assert "Failed to store embedding" not in caplog.text
