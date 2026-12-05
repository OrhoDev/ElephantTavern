"""Analyst extract episodic lane (RRF query + retrieve_memory_context)."""

from __future__ import annotations

from engine.analyst.context import (
    assemble_analyst_turn_message,
    build_analyst_episodic_slice,
    build_analyst_retrieval_query,
)
from engine.continuation import CONTINUATION_SENTINEL
from engine.memory_store import normalize_memory_event_id, replace_turn_episodic_event
from engine.turn_history import ingest_narrator_turn, ingest_player_turn


def test_continuation_query_ignores_sentinel_and_uses_anchor_and_narration():
    ctx = {
        "_continuation_turn": True,
        "_continuation_anchor": "Ren still at the counter.",
        "scene": "Diner",
        "history": [],
    }
    q = build_analyst_retrieval_query(
        ctx,
        user_input=CONTINUATION_SENTINEL,
        narration="Jordan leaves through the door.",
    )
    assert CONTINUATION_SENTINEL not in q
    assert "counter" in q.lower()
    assert "door" in q.lower() or "jordan" in q.lower()


def test_analyst_episodic_excludes_recent_history_turns(fresh_db):
    save_id = "analyst-episodic-rrf"
    sid = normalize_memory_event_id(save_id)
    old_quote = (
        "Player: I bought the Ethiopian blend at Crossing Gate.\n"
        "Narrator: Ren took the cup without thanking him."
    )
    recent_quote = (
        "Player: What is going on?\n"
        "Narrator: Ren whispered the eviction notice in the kitchen."
    )
    replace_turn_episodic_event(sid, 1, old_quote, witnesses=["Ren Carver"])
    replace_turn_episodic_event(sid, 3, recent_quote, witnesses=["Ren Carver"])

    hist = []
    for _ in range(3):
        hist.append(ingest_player_turn("beat"))
        hist.append(ingest_narrator_turn("reply"))
    ctx = {
        "memory_session_id": save_id,
        "turn_count": 4,
        "scene": "Kitchen",
        "characters": [{"name": "Ren Carver"}],
        "history": hist,
    }
    block = build_analyst_episodic_slice(
        ctx,
        user_input="Crossing Gate Ethiopian blend",
        narration="Ren remembers the betrayal oath.",
        history_max_turns=3,
    )
    assert "<analyst_episodic>" in block
    assert "Ethiopian" in block or "Crossing Gate" in block
    assert "eviction notice" not in block


def test_assemble_includes_analyst_episodic_when_hits_exist(fresh_db):
    save_id = "analyst-assemble-epi"
    sid = normalize_memory_event_id(save_id)
    replace_turn_episodic_event(
        sid,
        1,
        "Player: Crossing Gate run.\nNarrator: Ethiopian blend secured.",
        witnesses=["Ren Carver"],
    )
    ctx = {
        "memory_session_id": save_id,
        "turn_count": 4,
        "scene": "Kitchen",
        "characters": [{"name": "Ren Carver"}],
        "history": [
            ingest_player_turn("a"),
            ingest_narrator_turn("b"),
            ingest_player_turn("c"),
            ingest_narrator_turn("d"),
        ],
    }
    msg = assemble_analyst_turn_message(
        "Alex",
        "Ethiopian blend Crossing Gate",
        "Ren nods at the bag.",
        context=ctx,
    )
    assert "<analyst_episodic>" in msg
    assert "<memory_slice>" not in msg
    assert len(msg) <= 7300
    assert isinstance(ctx.get("_last_analyst_retrieval_debug"), dict)


def test_assemble_skips_episodic_on_non_material_turn(fresh_db):
    save_id = "analyst-assemble-skip-epi"
    sid = normalize_memory_event_id(save_id)
    replace_turn_episodic_event(
        sid,
        1,
        "Player: Crossing Gate run.\nNarrator: Ethiopian blend secured.",
        witnesses=["Ren Carver"],
    )
    ctx = {
        "memory_session_id": save_id,
        "turn_count": 4,
        "scene": "Kitchen",
        "characters": [{"name": "Ren Carver"}],
        "_analyst_material": {"hit": False, "reason": "stable_turn"},
        "history": [
            ingest_player_turn("a"),
            ingest_narrator_turn("b"),
        ],
    }
    msg = assemble_analyst_turn_message(
        "Alex",
        "Ethiopian blend Crossing Gate",
        "Ren nods at the bag.",
        context=ctx,
    )
    assert "<analyst_episodic>" not in msg
    assert ctx.get("_last_analyst_retrieval_debug", {}).get("skipped") == "non_material"
