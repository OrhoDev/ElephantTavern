"""Bundled ONNX embedder: order, width, and a missing file."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from engine.embedding import (
    SQLITE_VEC_DIM,
    embed_text_with_meta,
    embedding_attempt_chain,
    vec_dim_ok,
)
from engine.embedding_bundled import bundled_cache_dir, embed_bundled


def test_auto_tries_bundled_first_when_weights_exist():
    with (
        patch("engine.embedding.bundled_model_ready", return_value=True),
        patch("engine.embedding._cached_ollama_reachable", return_value=True),
        patch("engine.embedding.get_key", return_value="key"),
    ):
        chain = embedding_attempt_chain({"rag": {"embedding_provider": "auto"}})
    assert [s.provider for s in chain][:2] == ["bundled", "ollama"]
    assert chain[0].dimensions == SQLITE_VEC_DIM


def test_missing_weights_do_not_raise_and_fall_through():
    with (
        patch("engine.embedding.bundled_model_ready", return_value=False),
        patch("engine.embedding_bundled.bundled_cache_dir", return_value=None),
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.get_key", side_effect=lambda name: "key" if name == "GEMINI_API_KEY" else None),
        patch("engine.embedding._embed_gemini", return_value=[0.5] * SQLITE_VEC_DIM),
    ):
        vec, key = embed_text_with_meta(
            "a gift from her sister",
            {"rag": {"embedding_provider": "bundled"}},
        )
    assert vec_dim_ok(vec, SQLITE_VEC_DIM)
    assert key == "gemini:gemini-embedding-001"


def test_bundled_vector_must_be_768():
    short = [0.1] * 8
    with (
        patch("engine.embedding.bundled_model_ready", return_value=True),
        patch("engine.embedding.embed_bundled", return_value=short),
        patch("engine.embedding._embed_ollama", return_value=None),
        patch("engine.embedding._cached_ollama_reachable", return_value=False),
        patch("engine.embedding.get_key", return_value=None),
    ):
        vec, key = embed_text_with_meta(
            "a gift from her sister",
            {"rag": {"embedding_provider": "bundled"}},
        )
    assert vec is None
    assert vec_dim_ok(short, SQLITE_VEC_DIM) is False


def test_bundled_text_gets_the_nomic_task_prefix():
    seen: list[str] = []

    class _Fake:
        def embed(self, docs):
            seen.extend(docs)
            yield [1.0] * SQLITE_VEC_DIM

    with (
        patch("engine.embedding_bundled.bundled_cache_dir", return_value=Path(".")),
        patch("engine.embedding_bundled._load", return_value=_Fake()),
    ):
        query = embed_bundled("necklace", purpose="query")
        document = embed_bundled("a gift from her sister", purpose="document")
    assert query is not None and document is not None
    assert seen == [
        "search_query: necklace",
        "search_document: a gift from her sister",
    ]


def test_embed_bundled_returns_none_without_a_file():
    with patch("engine.embedding_bundled.bundled_cache_dir", return_value=None):
        assert embed_bundled("necklace") is None


@pytest.mark.skipif(bundled_cache_dir() is None, reason="quantized nomic weights are not downloaded")
def test_gift_paraphrase_beats_the_radiator():
    gift = embed_bundled("She gave her a gift from her sister.", purpose="document")
    radiator = embed_bundled("The radiator knocked all night.", purpose="document")
    query = embed_bundled("What did she give her?", purpose="query")
    assert gift and radiator and query
    assert len(gift) == SQLITE_VEC_DIM

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    assert dot(query, gift) > dot(query, radiator)
