"""Recursive CTE relation traversal."""

from __future__ import annotations

import engine.memory_store as ms
from engine.memory.retrieval import query_relations_recursive, retrieve_memory_context
from engine.memory_store import create_entity, set_relation


def _seed_chain():
    kim = create_entity("Ren Carver", "character", world_id="test")
    stephen = create_entity("Toll Clerk", "character", world_id="test")
    scott = create_entity("Mira Ashford", "character", world_id="test")
    set_relation(kim, "bandmate", stephen, strength=0.8, valence="positive")
    set_relation(stephen, "knows", scott, strength=0.6, valence="neutral")
    return kim, stephen, scott


def test_recursive_cte_finds_multi_hop_chain():
    _seed_chain()
    chains = query_relations_recursive("Ren Carver", limit_depth=3, max_rows=8)
    assert chains
    ends = {str(c.get("end_name") or "") for c in chains}
    assert "Mira Ashford" in ends or any("Mira Ashford" in str(c.get("chain") or "") for c in chains)


def test_recursive_cte_excludes_superseded_edges():
    kim = create_entity("Ren Carver", "character", world_id="test")
    scott = create_entity("Mira Ashford", "character", world_id="test")
    set_relation(kim, "rival", scott, strength=0.9, valence="negative")
    conn = ms._connect()
    try:
        conn.execute(
            """
            UPDATE relations SET superseded_by = id
            WHERE subject_id = ? AND object_id = ?
            """,
            (kim, scott),
        )
        conn.commit()
    finally:
        conn.close()
    chains = query_relations_recursive("Ren Carver", limit_depth=2, max_rows=4)
    assert not any(str(c.get("end_name")) == "Mira Ashford" for c in chains)


def test_retrieve_memory_context_includes_recursive_chains():
    _seed_chain()
    hits = retrieve_memory_context(
        query="band relationships",
        session_id=None,
        active_entity_names=["Ren Carver"],
        limit_per_source=2,
        total_limit=6,
        include_graph=True,
    )
    graph_hits = [h for h in hits if h.get("source") == "graph"]
    assert graph_hits
    assert any("--" in str(h.get("content") or "") for h in graph_hits)
