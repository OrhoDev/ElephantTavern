"""Live ONNX embedder: width, prefixes, paraphrase, and sqlite-vec recall.

Skipped when the quantized Nomic file is not on disk. These tests load the
real model once (module cache) and do not call Ollama or cloud APIs.
"""

from __future__ import annotations

import math
from unittest.mock import patch

import pytest

from engine.embedding import (
    SQLITE_VEC_DIM,
    embed_text,
    embed_text_with_meta,
    embedding_attempt_chain,
    vec_dim_ok,
)
from engine.embedding_bundled import bundled_model_ready, embed_bundled, reset_bundled_model

pytestmark = pytest.mark.skipif(
    not bundled_model_ready(),
    reason="quantized nomic weights or fastembed are not available",
)

BUNDLED = {"rag": {"embedding_provider": "bundled"}}


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _norm(a) -> float:
    return math.sqrt(sum(x * x for x in a))


def _cosine(a, b) -> float:
    denom = _norm(a) * _norm(b)
    return _dot(a, b) / denom if denom else 0.0


@pytest.fixture(scope="module", autouse=True)
def _load_once():
    reset_bundled_model()
    yield
    reset_bundled_model()


def test_live_ready_and_auto_puts_bundled_first():
    assert bundled_model_ready() is True
    with (
        patch("engine.embedding._cached_ollama_reachable", return_value=True),
        patch("engine.embedding.get_key", return_value="key"),
    ):
        chain = embedding_attempt_chain({"rag": {"embedding_provider": "auto"}})
    assert chain[0].provider == "bundled"
    assert chain[0].dimensions == SQLITE_VEC_DIM
    assert chain[0].model_key.startswith("bundled:")


def test_live_vector_is_768_finite_and_unit_length():
    vec = embed_bundled("She handed over a small wrapped box.", purpose="document")
    assert vec is not None
    assert len(vec) == SQLITE_VEC_DIM
    assert all(math.isfinite(x) for x in vec)
    length = _norm(vec)
    assert 0.99 <= length <= 1.01


def test_live_empty_and_whitespace_return_none():
    assert embed_bundled("") is None
    assert embed_bundled("   \n\t  ") is None


def test_live_query_and_document_prefixes_are_not_the_same_vector():
    text = "the watchword is cinder-nine"
    q = embed_bundled(text, purpose="query")
    d = embed_bundled(text, purpose="document")
    assert q and d
    assert q != d
    assert _cosine(q, d) > 0.7


def test_live_gift_paraphrase_beats_the_radiator():
    gift = embed_bundled("She gave her a gift from her sister.", purpose="document")
    radiator = embed_bundled("The radiator knocked all night.", purpose="document")
    query = embed_bundled("What did she give her?", purpose="query")
    assert gift and radiator and query
    assert _cosine(query, gift) > _cosine(query, radiator)


def test_live_necklace_query_needs_the_word_in_the_turn():
    """Nomic will not infer that the gift was a necklace. The turn has to say so."""
    named = embed_bundled(
        "She tucked the silver necklace from her sister into her coat.",
        purpose="document",
    )
    gift_only = embed_bundled("She gave her a gift from her sister.", purpose="document")
    radiator = embed_bundled("The radiator knocked all night.", purpose="document")
    query = embed_bundled("Where is the necklace?", purpose="query")
    assert named and gift_only and radiator and query
    assert _cosine(query, named) > _cosine(query, radiator)
    assert _cosine(query, named) > _cosine(query, gift_only)


def test_live_watchword_paraphrase_beats_unrelated_turn():
    secret = embed_bundled(
        "Jordan leans in. The watchword is cinder-nine. Ren nods once.",
        purpose="document",
    )
    weather = embed_bundled(
        "Rain sheets the Video Store windows. Ren flips a tape.",
        purpose="document",
    )
    query = embed_bundled("What was the passphrase they agreed on?", purpose="query")
    assert secret and weather and query
    assert _cosine(query, secret) > _cosine(query, weather)


def test_live_vault_code_paraphrase():
    vault = embed_bundled(
        "Behind the false panel the combination was seven four two.",
        purpose="document",
    )
    diner = embed_bundled(
        "The diner coffee was burnt and the pie was gone by noon.",
        purpose="document",
    )
    query = embed_bundled("What is the vault code?", purpose="query")
    assert vault and diner and query
    assert _cosine(query, vault) > _cosine(query, diner)


def test_live_long_turn_still_embeds_768():
    body = (
        "Ren Carver sets her tally sticks on the radiator and tells Jordan the "
        "necklace from her sister is in the left coat pocket. "
    ) * 20
    assert len(body) > 1200
    vec = embed_bundled(body, purpose="document")
    assert vec_dim_ok(vec, SQLITE_VEC_DIM)


def test_live_public_api_uses_bundled_and_skips_cloud():
    with (
        patch("engine.embedding._embed_openai", side_effect=AssertionError("openai")),
        patch("engine.embedding._embed_gemini", side_effect=AssertionError("gemini")),
        patch("engine.embedding._embed_ollama", side_effect=AssertionError("ollama")),
    ):
        vec, key = embed_text_with_meta(
            "a gift from her sister",
            BUNDLED,
            purpose="document",
        )
    assert vec_dim_ok(vec, SQLITE_VEC_DIM)
    assert key.startswith("bundled:")
    assert embed_text("Where is the necklace?", BUNDLED, purpose="query") is not None


def test_live_sqlite_vec_recalls_the_paraphrased_turn(fresh_db):
    from engine.memory.retrieval import _embed_and_store_event, search_events_semantic
    from engine.memory_store import get_db_connection, log_event

    sid = 77
    gift_text = "She gave her a gift from her sister."
    heat_text = "The radiator knocked all night."
    gift_id = int(log_event(sid, 1, "turn", gift_text))
    heat_id = int(log_event(sid, 2, "turn", heat_text))
    _embed_and_store_event(gift_id, gift_text, BUNDLED)
    _embed_and_store_event(heat_id, heat_text, BUNDLED)

    conn = get_db_connection()
    try:
        stored = conn.execute("SELECT COUNT(*) AS n FROM event_vec").fetchone()["n"]
        model = conn.execute(
            "SELECT model FROM event_embeddings WHERE event_id = ?",
            (gift_id,),
        ).fetchone()["model"]
    finally:
        conn.close()
    assert int(stored) == 2
    assert str(model).startswith("bundled:")

    with (
        patch("engine.embedding._embed_openai", return_value=None),
        patch("engine.embedding._embed_gemini", return_value=None),
        patch("engine.embedding._embed_ollama", return_value=None),
    ):
        hits = search_events_semantic("What did she give her?", sid, limit=2, config=BUNDLED)
    assert hits
    assert int(hits[0]["id"]) == gift_id
    assert "sister" in str(hits[0]["content"])
