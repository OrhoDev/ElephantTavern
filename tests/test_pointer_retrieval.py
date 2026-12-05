"""Retrieve-time milestone → turn pointer expansion (no extra stored column)."""

from engine.memory.retrieval import (
    expand_milestone_hits_to_turns,
    filter_episodic_hits_for_prompt,
    retrieve_memory_context,
    search_events_bm25,
)
from engine.memory_store import log_event, normalize_memory_event_id, replace_turn_episodic_event

MILESTONE_TEXT = "Crossing Gate coffee betrayal oath sealed the pact"
TURN_QUOTE = "Player: I bought the Ethiopian blend.\nNarrator: Ren took the cup without thanking him."


def test_milestone_expands_to_turn_quote_not_summary():
    sid = normalize_memory_event_id("pointer-expand")
    log_event(
        sid,
        4,
        "milestone",
        MILESTONE_TEXT,
        is_milestone=True,
        witnesses=["Ren Carver"],
    )
    replace_turn_episodic_event(sid, 4, TURN_QUOTE, witnesses=["Ren Carver"])

    hits = search_events_bm25("Crossing Gate coffee betrayal oath", session_id=sid, limit=8)
    assert any(str(h.get("type") or "") == "milestone" for h in hits)

    injectable = filter_episodic_hits_for_prompt(hits)
    assert 4 in injectable
    body = injectable[4]["content"]
    assert "Ethiopian blend" in body
    assert "betrayal oath" not in body
    assert injectable[4]["type"] == "turn"


def test_missing_turn_row_drops_milestone():
    sid = normalize_memory_event_id("pointer-missing")
    log_event(
        sid,
        7,
        "milestone",
        MILESTONE_TEXT,
        is_milestone=True,
        witnesses=["Ren Carver"],
    )
    expanded = expand_milestone_hits_to_turns(
        [{"id": 1, "type": "milestone", "session_id": sid, "turn_number": 7, "content": MILESTONE_TEXT}]
    )
    assert expanded == []
    assert filter_episodic_hits_for_prompt(
        [{"id": 1, "type": "milestone", "session_id": sid, "turn_number": 7, "content": MILESTONE_TEXT}]
    ) == {}


def test_witness_private_turn_stays_dropped():
    sid = normalize_memory_event_id("pointer-witness")
    log_event(
        sid,
        3,
        "milestone",
        MILESTONE_TEXT,
        is_milestone=True,
        witnesses=["Ren Carver"],
    )
    replace_turn_episodic_event(
        sid,
        3,
        TURN_QUOTE,
        witnesses=["Ren Carver"],
    )
    hits = retrieve_memory_context(
        "Crossing Gate coffee betrayal oath",
        session_id=sid,
        include_graph=False,
        scene_names=["Ren Carver", "Mira Ashford"],
        total_limit=5,
        limit_per_source=5,
    )
    injectable = filter_episodic_hits_for_prompt(hits)
    assert 3 not in injectable
    assert not any("Ethiopian blend" in str(h.get("content") or "") for h in hits)
