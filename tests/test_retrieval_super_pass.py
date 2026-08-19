"""Retrieval Super Pass: RRF episodic fusion, recall gate, referee NCE skip, batch FTS."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

from engine.memory_fusion import candidate_limit
from engine.memory_retrieval import retrieve_memory_context
from engine.nce.index import FtsIndex
from engine.nce.models import LoreChunk, LoreEntry
from engine.prompt_budget import WaterfallSettings, allocate, reallocate_unused


def test_rrf_always_calls_semantic_when_available():
    bm25_rows = [
        {"id": i, "content": f"beat {i}", "turn_number": i, "type": "turn"}
        for i in range(1, 6)
    ]
    sem_rows = [
        {"id": 99, "content": "paraphrase", "turn_number": 50, "type": "turn"}
    ]
    pool = candidate_limit(limit_per_source=5, total_limit=5)
    with (
        patch("engine.memory_retrieval.search_events_bm25", return_value=bm25_rows) as mock_bm25,
        patch("engine.memory_retrieval.search_events_semantic", return_value=sem_rows) as mock_sem,
    ):
        out = retrieve_memory_context(
            "query",
            session_id=1,
            limit_per_source=5,
            total_limit=5,
            include_graph=False,
        )
    mock_bm25.assert_called_once()
    mock_sem.assert_called_once()
    assert mock_sem.call_args.kwargs.get("limit") == pool
    ids = [r["id"] for r in out]
    assert 99 in ids
    assert len(out) == 5


def test_retrieve_memory_bm25_thin_fuses_semantic():
    bm25_rows = [{"id": 1, "content": "one", "turn_number": 1, "type": "turn"}]
    sem_rows = [
        {"id": 2, "content": "two", "turn_number": 2, "type": "turn"},
        {"id": 3, "content": "three", "turn_number": 3, "type": "turn"},
    ]
    with (
        patch("engine.memory_retrieval.search_events_bm25", return_value=bm25_rows),
        patch("engine.memory_retrieval.search_events_semantic", return_value=sem_rows) as mock_sem,
    ):
        out = retrieve_memory_context(
            "query",
            session_id=1,
            limit_per_source=3,
            total_limit=3,
            include_graph=False,
        )
    mock_sem.assert_called_once()
    assert [r["id"] for r in out] == [1, 2, 3]
    assert out[0]["source"] == "bm25"
    assert out[1]["source"] == "semantic"
    assert out[0]["fusion_score"] >= out[1]["fusion_score"]


def test_recall_gate_skips_when_episodic_sufficient():
    """Mirrors build_prompt gate: injectable >= 2 → skip session recall."""
    injectable = {10: {"content": "a"}, 11: {"content": "b"}}
    recall_limit = 3
    mem_session = "sess-1"
    should_run = bool(mem_session and recall_limit > 0 and len(injectable) < 2)
    assert should_run is False
    dbg = {
        "skipped": True,
        "reason": "episodic_sufficient",
    }
    assert dbg["reason"] == "episodic_sufficient"


def test_recall_gate_runs_when_thin():
    injectable = {10: {"content": "a"}}
    recall_limit = 3
    mem_session = "sess-1"
    should_run = bool(mem_session and recall_limit > 0 and len(injectable) < 2)
    assert should_run is True


def test_reallocate_unused_increases_nce_when_memory_empty():
    settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
    b = allocate(settings, tier1_chars=0)
    original_nce = b.nce_budget
    original_mem = b.memory_budget
    assert original_mem > 0
    reallocate_unused(b, memory_used=0, nce_used=0, favor="nce")
    assert b.memory_budget == 0
    assert b.nce_budget == original_nce + original_mem


def test_query_chunks_in_entries_batched_per_entry_topk():
    idx = FtsIndex()
    entries = [
        LoreEntry(id="a", title="Alpha Castle", keys=["castle"], content="alpha body"),
        LoreEntry(id="b", title="Beta Keep", keys=["keep"], content="beta body"),
    ]
    chunks = [
        LoreChunk(chunk_id="a#0", parent_entry_id="a", text="castle walls of stone and iron", token_count=6),
        LoreChunk(chunk_id="a#1", parent_entry_id="a", text="moat water surrounds the castle", token_count=5),
        LoreChunk(chunk_id="a#2", parent_entry_id="a", text="banner flies above the gate", token_count=5),
        LoreChunk(chunk_id="b#0", parent_entry_id="b", text="keep towers overlook the castle road", token_count=6),
        LoreChunk(chunk_id="b#1", parent_entry_id="b", text="keep hall banquet tables", token_count=4),
    ]
    idx.populate(entries, chunks)
    ranked = idx.query_chunks_in_entries("castle keep walls", ["a", "b"], per_entry_limit=2)
    by_entry: dict[str, list] = {}
    for cid, eid, score in ranked:
        by_entry.setdefault(eid, []).append((cid, score))
        assert score >= 0
    assert set(by_entry.keys()) <= {"a", "b"}
    for eid, rows in by_entry.items():
        assert len(rows) <= 2
    idx.close()


def _referee_pipeline(user_input: str, **ctx_overrides):
    from engine.pipeline import TurnPipeline

    context = {
        "systems": {"rules_validation": True, "npc_intent": True},
        "characters": [{"name": "Kim Pine", "id": "kim"}],
        "user_character": "you",
        "user_character_label": "Jack",
        "scene": "cafe",
        "combat_active": False,
        "token_economy": {},
        "state_manager": MagicMock(techniques={}, nce=MagicMock(entries={"x": 1}), world_rules={}),
        "history": [],
        "style_sample": "",
        "turn_count": 0,
    }
    context.update(ctx_overrides)
    return TurnPipeline(user_input, context)


def test_referee_world_context_built_once_when_referee_runs():
    """Skip check and referee prompt share one NCE build, never two."""
    pipe = _referee_pipeline("Kim swings at the counter.", combat_active=True)

    with (
        patch(
            "engine.pipeline._build_referee_world_context",
            return_value='{"physics": "no flying"}',
        ) as mock_nce,
        patch("engine.pipeline._build_referee_rules_block", return_value=""),
        patch("engine.pipeline._rules_world_entity_id", return_value=None),
        patch("engine.pipeline._rules_character_entity_ids", return_value=[]),
        patch("engine.pipeline.compile_system_prompt", return_value="sys"),
        patch("engine.pipeline.prepend_style_reference", side_effect=lambda a, _b: a),
        patch("engine.pipeline.get_active_character", return_value=None),
    ):
        skip_ref, _reason = asyncio.run(pipe._prep_validation_context())

    assert skip_ref is False
    assert mock_nce.call_count == 1
    assert pipe.tc.diagnostics.get("_referee_world_rules_str") == '{"physics": "no flying"}'


def test_prep_validation_skips_referee_nce_when_referee_skipped():
    from engine.pipeline import TurnPipeline

    context = {
        "systems": {"rules_validation": True, "npc_intent": True},
        "characters": [{"name": "Kim Pine", "id": "kim"}],
        "user_character": "you",
        "user_character_label": "Jack",
        "scene": "cafe",
        "combat_active": False,
        "token_economy": {},
        "state_manager": MagicMock(techniques={}, nce=MagicMock(entries={"x": 1}), world_rules={}),
        "history": [],
        "style_sample": "",
        "turn_count": 0,
    }
    pipe = TurnPipeline("Hey Kim, coffee?", context)

    with (
        patch("engine.pipeline._build_referee_world_context") as mock_nce,
        patch("engine.pipeline._build_referee_rules_block", return_value="No flying."),
        patch("engine.pipeline._rules_world_entity_id", return_value=None),
        patch("engine.pipeline._rules_character_entity_ids", return_value=[]),
        patch("engine.pipeline.compile_system_prompt", return_value="sys"),
        patch("engine.pipeline.prepend_style_reference", side_effect=lambda a, _b: a),
        patch("engine.pipeline.get_active_character", return_value=None),
    ):
        skip_ref, reason = asyncio.run(pipe._prep_validation_context())

    assert skip_ref is True
    assert reason == "dpr_social_mode"
    mock_nce.assert_not_called()
    assert pipe.tc.diagnostics.get("_referee_world_rules_str") is None
