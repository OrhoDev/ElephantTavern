"""Vector / ANN efficiency: k overfetch, turn-only embeds, no JSON float dumps."""

from unittest.mock import patch

from engine.memory.retrieval import (
    SEMANTIC_K_CAP,
    _embed_and_store_event,
    semantic_ann_k,
)
from engine.memory_store import log_event, normalize_memory_event_id, replace_turn_episodic_event


def test_semantic_ann_k_overfetches_before_session_filter():
    assert semantic_ann_k(5) >= 64
    assert semantic_ann_k(5) == max(64, 5 * 16)
    assert semantic_ann_k(100) == SEMANTIC_K_CAP


def test_embed_skips_milestone_http_and_vec():
    sid = normalize_memory_event_id("embed-skip-ms")
    eid = log_event(sid, 2, "milestone", "plot oath", is_milestone=True, witnesses=["Kim"])
    with patch("engine.memory.retrieval.embed_text_with_meta") as mock_embed:
        _embed_and_store_event(eid, "plot oath")
        mock_embed.assert_not_called()


def test_embed_turn_stores_float32_not_json():
    sid = normalize_memory_event_id("embed-turn-bin")
    eid = replace_turn_episodic_event(
        sid, 1, "Player: hi\nNarrator: Kim nodded.", witnesses=["Kim"]
    )
    vec = [0.01] * 768
    with patch("engine.memory.retrieval.embed_text_with_meta", return_value=(vec, "ollama:nomic-embed-text")):
        _embed_and_store_event(eid, "Player: hi\nNarrator: Kim nodded.")
    from engine.memory.schema import get_db_connection

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT embedding, model FROM event_embeddings WHERE event_id = ?",
            (eid,),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    blob = row["embedding"]
    assert isinstance(blob, (bytes, memoryview, bytearray))
    assert bytes(blob)[:1] != b"["
    assert b"0.01" not in bytes(blob)
