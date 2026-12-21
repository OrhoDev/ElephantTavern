"""Episodic BM25 + semantic reciprocal rank fusion."""

from __future__ import annotations

from unittest.mock import patch

from engine.memory.retrieval import (
    DEFAULT_RRF_K,
    candidate_limit,
    fuse_episodic_hits,
    reciprocal_rank_fusion,
    rerank_episodic_shortlist,
    retrieve_memory_context,
    retrieve_witnessed_episodic,
    shortlist_limit,
)
from engine.memory_store import log_event


def test_rrf_doc_in_both_lists_beats_single_lane():
    fused = reciprocal_rank_fusion([["A", "B"], ["A", "C"]], k=DEFAULT_RRF_K)
    assert [doc_id for doc_id, _score in fused][0] == "A"
    scores = dict(fused)
    assert scores["A"] > scores["B"]
    assert scores["A"] > scores["C"]


def test_rrf_tie_break_is_first_seen():
    fused = reciprocal_rank_fusion([["B"], ["C"]], k=DEFAULT_RRF_K)
    assert [doc_id for doc_id, _score in fused] == ["B", "C"]
    assert fused[0][1] == fused[1][1]


def test_fuse_promotes_semantic_only_needle_above_bm25_noise():
    noise = [
        {"id": i, "content": f"weather market tavern {i}", "turn_number": i, "type": "turn"}
        for i in range(1, 11)
    ]
    needle = {
        "id": 42,
        "content": "The vault code is 4-8-15-16-23-42.",
        "turn_number": 50,
        "type": "turn",
    }
    fused = fuse_episodic_hits(noise, [needle], total_limit=5)
    ids = [row["id"] for row in fused]
    assert 42 in ids
    needle_row = next(row for row in fused if row["id"] == 42)
    assert needle_row["source"] == "semantic"
    assert needle_row["semantic_rank"] == 1
    assert needle_row["bm25_rank"] is None


def test_fuse_marks_overlap_as_fused():
    bm25 = [{"id": 1, "content": "both", "turn_number": 1, "type": "turn"}]
    semantic = [{"id": 1, "content": "both", "turn_number": 1, "type": "turn"}]
    fused = fuse_episodic_hits(bm25, semantic, total_limit=3)
    assert len(fused) == 1
    assert fused[0]["source"] == "fused"
    assert fused[0]["bm25_rank"] == 1
    assert fused[0]["semantic_rank"] == 1
    assert fused[0]["fusion_score"] > 0


def test_shortlist_limit_overfetches():
    assert shortlist_limit(5) == 16
    assert shortlist_limit(8) == 24


def test_rerank_promotes_high_score_semantic_over_bm25_chatter():
    """Local shortlist rerank lifts a semantic needle above lexical chatter."""
    # Equal fusion scores so semantic relevance decides (min-max becomes flat).
    chatter = [
        {
            "id": i,
            "content": f"weather market tavern ledger blotter chatter beat {i}",
            "turn_number": i,
            "type": "turn",
            "fusion_score": 0.016,
            "bm25_rank": i,
            "semantic_rank": None,
            "source": "bm25",
        }
        for i in range(1, 6)
    ]
    needle = {
        "id": 99,
        "content": "Jordan whispered that the watchword is cinder-nine at the inner wicket.",
        "turn_number": 50,
        "type": "turn",
        "fusion_score": 0.016,
        "bm25_rank": None,
        "semantic_rank": 1,
        "source": "semantic",
        "score": 0.99,
    }
    shortlist = chatter + [needle]
    query = "What passphrase did I give Ren at the gate?"
    out = rerank_episodic_shortlist(query, shortlist, total_limit=5)
    assert len(out) == 5
    assert out[0]["id"] == 99
    assert out[0].get("rerank_score", 0) >= out[1].get("rerank_score", 0)


def test_fuse_semantic_only_cap_param():
    noise = [
        {"id": i, "content": f"chatter {i}", "turn_number": i, "type": "turn"}
        for i in range(1, 8)
    ]
    needles = [
        {"id": 100 + i, "content": f"secret {i}", "turn_number": 40 + i, "type": "turn"}
        for i in range(3)
    ]
    capped1 = fuse_episodic_hits(noise, needles, total_limit=10)
    capped2 = fuse_episodic_hits(noise, needles, total_limit=10, semantic_only_cap=2)
    sem1 = [r for r in capped1 if r.get("source") == "semantic"]
    sem2 = [r for r in capped2 if r.get("source") == "semantic"]
    assert len(sem1) == 1
    assert len(sem2) == 2


def test_rrf_always_calls_semantic_when_available():
    bm25_rows = [
        {"id": i, "content": f"beat {i}", "turn_number": i, "type": "turn"}
        for i in range(1, 6)
    ]
    sem_rows = [
        {"id": 99, "content": "paraphrase needle", "turn_number": 50, "type": "turn"}
    ]
    pool = candidate_limit(limit_per_source=5, total_limit=5)
    debug: dict = {}
    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=bm25_rows) as mock_bm25,
        patch("engine.memory.retrieval.search_events_semantic", return_value=sem_rows) as mock_sem,
    ):
        out = retrieve_memory_context(
            "query",
            session_id=1,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
            out_debug=debug,
        )
    mock_bm25.assert_called_once()
    mock_sem.assert_called_once()
    assert mock_bm25.call_args.kwargs.get("limit") == pool
    assert mock_sem.call_args.kwargs.get("limit") == pool
    assert 99 in [row["id"] for row in out]
    assert debug["mode"] == "rrf"
    assert debug["bm25_candidates"] == 5
    assert debug["semantic_candidates"] == 1
    assert debug["fused_count"] == len(out)


def test_rag_min_score_drops_weak_semantic_hits():
    bm25 = [{"id": 1, "content": "bm25 keep", "turn_number": 1, "type": "turn"}]
    weak = {"id": 2, "content": "far", "turn_number": 2, "type": "turn", "distance": 10.0}
    strong = {"id": 3, "content": "near", "turn_number": 3, "type": "turn", "distance": 0.1}
    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=bm25),
        patch("engine.memory.retrieval.search_events_semantic", return_value=[weak, strong]),
    ):
        out = retrieve_memory_context(
            "query",
            session_id=1,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
            min_score=0.3,
        )
    ids = [row["id"] for row in out]
    assert 1 in ids
    assert 3 in ids
    assert 2 not in ids


def test_legacy_fill_skips_semantic_when_bm25_full():
    bm25_rows = [
        {"id": i, "content": f"beat {i}", "turn_number": i, "type": "turn"}
        for i in range(1, 6)
    ]
    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=bm25_rows),
        patch("engine.memory.retrieval.search_events_semantic") as mock_sem,
    ):
        out = retrieve_memory_context(
            "query",
            session_id=1,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
            config={"memory_retrieval_mode": "legacy_fill"},
        )
    mock_sem.assert_not_called()
    assert [row["id"] for row in out] == [1, 2, 3, 4, 5]
    assert all(row["source"] == "bm25" for row in out)


def test_paraphrase_needle_survives_full_bm25_fill(fresh_db):
    session_id = 77
    for i in range(1, 11):
        log_event(
            session_id,
            i,
            "turn",
            f"The weather at the market tavern stayed damp number {i}.",
        )
    needle_id = log_event(
        session_id,
        50,
        "turn",
        "The vault code is 4-8-15-16-23-42.",
    )
    from engine.memory.retrieval import search_events_bm25

    noise_hits = search_events_bm25("weather market tavern", session_id, limit=10)
    assert len(noise_hits) >= 5
    needle_row = {
        "id": needle_id,
        "content": "The vault code is 4-8-15-16-23-42.",
        "turn_number": 50,
        "type": "turn",
    }

    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=noise_hits),
        patch(
            "engine.memory.retrieval.search_events_semantic",
            return_value=[needle_row],
        ),
    ):
        fused = retrieve_memory_context(
            "What was the vault code?",
            session_id=session_id,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
        )
        legacy = retrieve_memory_context(
            "What was the vault code?",
            session_id=session_id,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
            config={"memory_retrieval_mode": "legacy_fill"},
        )

    assert needle_id in [row["id"] for row in fused]
    assert needle_id not in [row["id"] for row in legacy]


def test_witnessed_rrf_always_calls_semantic():
    bm25_rows = [
        {"id": 1, "content": "Mira mask fitting rehearsal", "turn_number": 3, "type": "turn"}
    ]
    sem_rows = [
        {"id": 2, "content": "paraphrased rehearsal", "turn_number": 4, "type": "turn"}
    ]
    with (
        patch(
            "engine.memory.retrieval.search_events_bm25_witnessed",
            return_value=bm25_rows,
        ) as mock_bm25,
        patch(
            "engine.memory.retrieval.search_events_semantic_witnessed",
            return_value=sem_rows,
        ) as mock_sem,
    ):
        out = retrieve_witnessed_episodic(
            "rehearsal",
            9,
            "Mira Ashford",
            limit=3,
        )
    mock_bm25.assert_called_once()
    mock_sem.assert_called_once()
    assert [row["id"] for row in out] == [1, 2]


def test_build_prompt_passes_current_turn_and_rrf_debug(monkeypatch):
    from engine.context import build_prompt

    class _StubState:
        world_name = "testworld"
        world_rules = {}
        techniques = {}
        characters = {}
        config = {}

        def retrieve_knowledge(self, *_args, **_kwargs):
            return []

        def get_retrieval_debug(self):
            return {}

        def select_dialogue_exchanges(self, *_args, **_kwargs):
            return []

        def get_dialogue_bank_debug(self):
            return {}

        def run_lore_context(self, *_args, **_kwargs):
            return None

    captured: dict = {}

    def _fake_retrieve(**kwargs):
        captured.update(kwargs)
        out_debug = kwargs.get("out_debug")
        if isinstance(out_debug, dict):
            out_debug["mode"] = "rrf"
            out_debug["bm25_candidates"] = 4
            out_debug["semantic_candidates"] = 3
            out_debug["fused_count"] = 2
        return [
            {
                "id": 1,
                "turn_number": 2,
                "type": "turn",
                "source": "fused",
                "fusion_score": 0.03,
                "bm25_rank": 1,
                "semantic_rank": 2,
                "content": "User: hi. Narrator: hello.",
            }
        ]

    monkeypatch.setattr("engine.memory.retrieval.retrieve_memory_context", _fake_retrieve)
    monkeypatch.setattr("engine.context.runtime.search_session_turns", lambda *_a, **_k: [])

    context = {
        "state_manager": _StubState(),
        "characters": [{"name": "Mira", "state": {"stats": {"hp": 100, "energy": 100}}}],
        "history": [],
        "scene": "Forest edge",
        "important": [],
        "user_character": "Player",
        "max_his_size": 6,
        "turn_count": 7,
        "token_economy": {},
        "memory_session_id": "sess_123",
        "systems": {},
        "rp_style": "balanced",
        "use_inventory": True,
        "session_prefs": {},
    }
    build_prompt(context, "I inspect the altar", npc_decisions="")
    assert captured.get("current_turn") == 7
    dbg = context.get("_last_memory_retrieval_debug") or {}
    assert dbg.get("mode") == "rrf"
    assert dbg.get("bm25_candidates") == 4
    assert dbg.get("semantic_candidates") == 3
    assert dbg.get("fused_count") == 2
    assert dbg.get("hit_count") == 1
    assert dbg["hits"][0]["fusion_score"] == 0.03
    assert dbg["hits"][0]["bm25_rank"] == 1
    assert dbg["hits"][0]["semantic_rank"] == 2


def test_cap_hits_to_current_turn_drops_in_progress_regen_draft():
    from engine.memory.retrieval import cap_hits_to_current_turn

    rows = [
        {"id": 41, "turn_number": 41, "type": "turn", "content": "I'll go get you your socks."},
        {"id": 43, "turn_number": 43, "type": "turn", "content": "You going to bed?"},
        {"id": "graph", "turn_number": None, "type": "relation", "content": "Ren-knows-Jordan"},
    ]
    out = cap_hits_to_current_turn(rows, 42)
    assert [row["id"] for row in out] == [41, "graph"]
    assert cap_hits_to_current_turn(rows, 0) == rows
    assert cap_hits_to_current_turn(rows, None) == rows


def test_retrieve_memory_context_hides_in_progress_turn():
    prior = {
        "id": 41,
        "content": "I'll go get you your socks.",
        "turn_number": 41,
        "type": "turn",
    }
    in_progress = {
        "id": 43,
        "content": "You going to bed?",
        "turn_number": 43,
        "type": "turn",
    }
    debug: dict = {}
    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=[]),
        patch(
            "engine.memory.retrieval.search_events_semantic",
            return_value=[prior, in_progress],
        ) as mock_sem,
    ):
        out = retrieve_memory_context(
            "purple socks",
            session_id=1,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
            current_turn=42,
            out_debug=debug,
        )
    assert mock_sem.call_args.kwargs.get("current_turn") == 42
    turns = [row["turn_number"] for row in out]
    assert 41 in turns
    assert 43 not in turns
    assert debug["fused_count"] == 1
    assert debug["semantic_candidates"] == 1
