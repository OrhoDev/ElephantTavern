"""Semantic index width follows the embedder. No network."""

from __future__ import annotations

import pytest

from engine.memory.vec_index import pack_f32, rebuild_index, table_width, wait_for_idle


def _cfg(model: str, dim: int) -> dict:
    return {
        "rag": {
            "embedding_provider": "ollama",
            "embedding_model": model,
            "embedding_dimensions": dim,
        }
    }


def _install_embedder(monkeypatch, calls: list[str]):
    def fake_meta(text, config=None, purpose="document"):
        rag = (config or {}).get("rag") or {}
        dim = int(rag.get("embedding_dimensions") or 768)
        model = str(rag.get("embedding_model") or "nomic-embed-text")
        calls.append(model)
        seed = 0.9 if "gift" in str(text).lower() else 0.2
        return [seed] + [0.0] * (dim - 1), f"ollama:{model}"

    def fake_get(text, config=None):
        vec, _key = fake_meta(text, config, purpose="query")
        calls.append("query")
        return vec

    monkeypatch.setattr("engine.memory.retrieval.embed_text_with_meta", fake_meta)
    monkeypatch.setattr("engine.memory.retrieval.get_embedding", fake_get)


def _require_vec():
    from engine.memory.schema import ensure_schema
    from engine.memory_store import get_db_connection

    ensure_schema()
    conn = get_db_connection()
    try:
        if table_width(conn) is None:
            pytest.skip("sqlite-vec is not available")
    finally:
        conn.close()


def test_narrow_index_accepts_its_width_and_rejects_a_wider_query(monkeypatch):
    _require_vec()
    calls: list[str] = []
    _install_embedder(monkeypatch, calls)
    from engine.memory.retrieval import _embed_and_store_event, search_events_semantic
    from engine.memory_store import get_db_connection, log_event

    event_id = int(log_event(11, 2, "turn", "She gave her a gift.", witnesses=["Ada"]))
    _embed_and_store_event(event_id, "She gave her a gift.", _cfg("all-minilm", 384))
    assert wait_for_idle()
    conn = get_db_connection()
    try:
        assert table_width(conn) == 384
        stored = conn.execute("SELECT COUNT(*) AS n FROM event_vec").fetchone()["n"]
    finally:
        conn.close()
    assert int(stored) == 1

    def wide(_text, _config=None):
        return [0.2] * 768

    monkeypatch.setattr("engine.memory.retrieval.get_embedding", wide)
    hits = search_events_semantic("gift", 11, limit=2, config=_cfg("all-minilm", 384))
    assert hits == []
    conn = get_db_connection()
    try:
        assert table_width(conn) == 384
    finally:
        conn.close()


def test_model_switch_replaces_the_index(monkeypatch):
    _require_vec()
    calls: list[str] = []
    _install_embedder(monkeypatch, calls)
    from engine.memory.retrieval import _embed_and_store_event, search_events_semantic
    from engine.memory_store import get_db_connection, log_event

    gift = int(log_event(12, 1, "turn", "She gave her a gift.", witnesses=["Ada"]))
    heat = int(log_event(12, 2, "turn", "The radiator knocked.", witnesses=["Ada"]))
    _embed_and_store_event(gift, "She gave her a gift.", _cfg("all-minilm", 384))
    assert wait_for_idle()
    _embed_and_store_event(heat, "The radiator knocked.", _cfg("mxbai-embed-large", 768))
    assert wait_for_idle()
    conn = get_db_connection()
    try:
        assert table_width(conn) == 768
    finally:
        conn.close()
    hits = search_events_semantic("gift", 12, limit=2, config=_cfg("mxbai-embed-large", 768))
    assert hits
    assert int(hits[0]["id"]) == gift


def test_same_model_refill_copies_blobs(monkeypatch):
    _require_vec()
    calls: list[str] = []
    _install_embedder(monkeypatch, calls)
    from engine.memory.retrieval import _embed_and_store_event
    from engine.memory_store import log_event

    first = int(log_event(13, 1, "turn", "She gave her a gift.", witnesses=["Ada"]))
    second = int(log_event(13, 2, "turn", "The radiator knocked.", witnesses=["Ada"]))
    _embed_and_store_event(first, "She gave her a gift.", _cfg("nomic-embed-text", 768))
    _embed_and_store_event(second, "The radiator knocked.", _cfg("nomic-embed-text", 768))
    assert wait_for_idle()
    used = len(calls)
    assert rebuild_index("ollama:nomic-embed-text", 768, _cfg("nomic-embed-text", 768))
    assert len(calls) == used


def test_legacy_matching_model_is_not_dropped(monkeypatch):
    _require_vec()
    calls: list[str] = []
    _install_embedder(monkeypatch, calls)
    from engine.memory.retrieval import _embed_and_store_event
    from engine.memory_store import get_db_connection, log_event

    kept = int(log_event(14, 1, "turn", "She gave her a gift.", witnesses=["Ada"]))
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM event_vec_meta")
        conn.execute(
            """
            INSERT INTO event_embeddings (event_id, embedding, model, created_at)
            VALUES (?, ?, ?, unixepoch())
            """,
            (kept, pack_f32([0.4] * 768), "ollama:nomic-embed-text"),
        )
        conn.execute(
            "INSERT INTO event_vec (rowid, embedding) VALUES (?, ?)",
            (999999, pack_f32([0.4] * 768)),
        )
        conn.commit()
    finally:
        conn.close()

    other = int(log_event(14, 2, "turn", "The radiator knocked.", witnesses=["Ada"]))
    _embed_and_store_event(other, "The radiator knocked.", _cfg("nomic-embed-text", 768))
    assert wait_for_idle()
    conn = get_db_connection()
    try:
        assert table_width(conn) == 768
        sentinel = conn.execute(
            "SELECT rowid FROM event_vec WHERE rowid = 999999"
        ).fetchone()
    finally:
        conn.close()
    assert sentinel is not None
