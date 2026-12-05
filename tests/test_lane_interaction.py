"""BM25, sqlite-vec, witnessed, and session-recall lanes share one turn quote."""

from unittest.mock import patch

from engine.memory.retrieval import (
    filter_episodic_hits_for_prompt,
    fuse_episodic_hits,
    recall_hits_for_prompt,
    retrieve_memory_context,
    retrieve_witnessed_episodic,
    search_events_bm25,
)
from engine.memory_store import log_event, normalize_memory_event_id, replace_turn_episodic_event
from engine.session_store import persist_session, search_session_turns
from engine.sqlite_connect import connect_sqlite
import engine.session_store as session_store

MILESTONE_TEXT = "Crossing Gate coffee betrayal oath sealed the pact"
TURN_QUOTE = (
    "Player: I bought the Ethiopian blend.\n"
    "Narrator: Ren took the cup without thanking him."
)


def _seed_pointer_beat(label: str, *, turn_witnesses, milestone_witnesses=None):
    sid = normalize_memory_event_id(label)
    log_event(
        sid,
        4,
        "milestone",
        MILESTONE_TEXT,
        is_milestone=True,
        witnesses=list(milestone_witnesses if milestone_witnesses is not None else turn_witnesses),
    )
    replace_turn_episodic_event(sid, 4, TURN_QUOTE, witnesses=list(turn_witnesses))
    return sid


def test_fuse_collapses_milestone_id_and_turn_id_for_same_beat():
    bm25 = [
        {
            "id": 10,
            "type": "turn",
            "session_id": 7,
            "turn_number": 4,
            "content": "Player: I bought Ethiopian blend.",
        }
    ]
    semantic = [
        {
            "id": 20,
            "type": "turn",
            "session_id": 7,
            "turn_number": 4,
            "content": TURN_QUOTE,
        }
    ]
    fused = fuse_episodic_hits(bm25, semantic, total_limit=5)
    assert len(fused) == 1
    assert fused[0]["source"] == "fused"
    assert fused[0]["fusion_key"] == "t:7:4"
    assert "Ren took the cup" in fused[0]["content"]
    assert "betrayal oath" not in fused[0]["content"]


def test_retrieve_fuses_bm25_milestone_with_semantic_turn():
    sid = _seed_pointer_beat("lane-fuse-rrf", turn_witnesses=["Ren Carver", "Mira Ashford"])
    bm25 = search_events_bm25("Crossing Gate coffee betrayal oath", session_id=sid, limit=8)
    assert any(str(h.get("type") or "") == "milestone" for h in bm25)

    turn_id = next(
        int(h["id"])
        for h in filter_episodic_hits_for_prompt(bm25).values()
    )
    semantic = [
        {
            "id": turn_id + 999999,
            "type": "turn",
            "session_id": sid,
            "turn_number": 4,
            "content": TURN_QUOTE,
            "witnesses_json": '["Ren Carver", "Mira Ashford"]',
        }
    ]
    debug = {}
    with patch("engine.memory.retrieval.search_events_semantic", return_value=semantic):
        hits = retrieve_memory_context(
            "Crossing Gate coffee betrayal oath",
            session_id=sid,
            include_graph=False,
            total_limit=5,
            limit_per_source=5,
            out_debug=debug,
            scene_names=["Ren Carver", "Mira Ashford"],
        )
    injectable = filter_episodic_hits_for_prompt(hits)
    assert list(injectable) == [4]
    assert "Ethiopian blend" in injectable[4]["content"]
    assert "betrayal oath" not in injectable[4]["content"]
    assert any(str(h.get("source") or "") == "fused" for h in hits)
    assert debug.get("fused_count") == 1


def test_witnessed_lane_expands_pointer_and_keeps_attendee():
    sid = _seed_pointer_beat("lane-wit-keep", turn_witnesses=["Ren Carver"])
    kim = retrieve_witnessed_episodic(
        "Crossing Gate coffee betrayal oath",
        sid,
        "Ren Carver",
        limit=3,
    )
    injectable = filter_episodic_hits_for_prompt(kim)
    assert 4 in injectable
    assert "Ethiopian blend" in injectable[4]["content"]
    assert "betrayal oath" not in injectable[4]["content"]


def test_witnessed_lane_drops_when_turn_row_excludes_npc():
    sid = _seed_pointer_beat(
        "lane-wit-drop",
        turn_witnesses=["Mira Ashford"],
        milestone_witnesses=["Ren Carver"],
    )
    kim = retrieve_witnessed_episodic(
        "Crossing Gate coffee betrayal oath",
        sid,
        "Ren Carver",
        limit=3,
    )
    assert 4 not in filter_episodic_hits_for_prompt(kim)
    assert not any("Ethiopian blend" in str(h.get("content") or "") for h in kim)


def test_session_recall_uses_events_turn_quote_and_skips_lane_b():
    save_id = "lane-recall-sess"
    sid = normalize_memory_event_id(save_id)
    persist_session(
        {
            "metadata": {"session_id": save_id, "world": "lane_world", "label": "recall"},
            "context": {"world": "lane_world"},
            "turn_log": [
                {
                    "turn": 4,
                    "user_input": "I bought the Ethiopian blend at Crossing Gate",
                    "panels": [
                        {
                            "type": "narration",
                            "text": "Ren took the cup without thanking him.",
                        }
                    ],
                }
            ],
        }
    )
    replace_turn_episodic_event(
        sid,
        4,
        TURN_QUOTE + " The oath was already live in events.",
        witnesses=["Ren Carver", "Mira Ashford"],
    )
    hits = search_session_turns(save_id, "Ethiopian blend Crossing Gate")
    assert hits
    assert "oath was already live in events" in str(hits[0].get("snippet") or "")
    skipped = recall_hits_for_prompt(
        save_id,
        "Ethiopian blend Crossing Gate",
        memory_session_id=sid,
        scene_names=["Ren Carver", "Mira Ashford"],
        injectable_turns=[4],
        limit=3,
    )
    assert skipped == []


def test_sessions_table_is_stub_not_document_clone():
    save_id = "lane-sessions-stub"
    blob = "x" * 4000
    persist_session(
        {
            "metadata": {"session_id": save_id, "world": "lane_world", "label": "stub"},
            "context": {"world": "lane_world", "padding": blob},
            "turn_log": [],
        }
    )
    conn = connect_sqlite(session_store.DB_PATH)
    try:
        save_row = conn.execute(
            "SELECT context_json FROM save_sessions WHERE session_id = ?",
            (save_id,),
        ).fetchone()
        stub = conn.execute(
            "SELECT context_json, turn_log_json, metadata_json FROM sessions WHERE session_id = ?",
            (save_id,),
        ).fetchone()
    finally:
        conn.close()
    assert blob in str(save_row["context_json"])
    assert stub["context_json"] == "{}"
    assert stub["turn_log_json"] == "[]"
    assert stub["metadata_json"] == "{}"


def test_bm25_turn_snippet_rehydrates_to_canonical_quote():
    sid = normalize_memory_event_id("lane-snippet")
    replace_turn_episodic_event(
        sid,
        6,
        TURN_QUOTE + " Canonical body, not an FTS window.",
        witnesses=["Ren Carver"],
    )
    hits = search_events_bm25("Ethiopian blend Canonical", session_id=sid, limit=5)
    assert hits
    injectable = filter_episodic_hits_for_prompt(hits)
    assert 6 in injectable
    assert "Canonical body, not an FTS window." in injectable[6]["content"]
    assert "**" not in injectable[6]["content"]


def test_unscoped_retrieve_does_not_scan_other_saves():
    other = normalize_memory_event_id("lane-other-save")
    replace_turn_episodic_event(
        other,
        2,
        "Secret vault code 4-8-15 lives in a different save.",
        witnesses=["Ren Carver"],
    )
    hits = retrieve_memory_context(
        "vault code 4-8-15",
        session_id=None,
        include_graph=False,
        total_limit=5,
        scene_names=["Ren Carver"],
    )
    assert hits == []
    leaked = [h for h in hits if "4-8-15" in str(h.get("content") or "")]
    assert leaked == []


def test_scoped_retrieve_does_not_cross_session():
    keep = normalize_memory_event_id("lane-keep-save")
    leak = normalize_memory_event_id("lane-leak-save")
    replace_turn_episodic_event(keep, 3, "Ren bought the Ethiopian blend here.", witnesses=["Ren Carver"])
    replace_turn_episodic_event(
        leak,
        3,
        "The other save whispered the Crossing Gate coffee betrayal oath.",
        witnesses=["Ren Carver"],
    )
    hits = retrieve_memory_context(
        "Ethiopian blend",
        session_id=keep,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Ren Carver"],
    )
    blob = " ".join(str(h.get("content") or "") for h in hits)
    assert "Ethiopian blend" in blob
    assert "other save" not in blob


def test_fts_control_chars_do_not_match_everything():
    sid = normalize_memory_event_id("lane-fts-poison")
    replace_turn_episodic_event(
        sid,
        1,
        "Ordinary tavern weather talk.",
        witnesses=["Ren Carver"],
    )
    hits = search_events_bm25('") OR 1=1 --', session_id=sid, limit=10)
    assert hits == []
    hits = search_events_bm25("AND OR NOT NEAR", session_id=sid, limit=10)
    assert hits == []


def test_witnessed_unscoped_is_empty():
    replace_turn_episodic_event(
        normalize_memory_event_id("lane-wit-unscoped"),
        1,
        "Ren Carver bass rehearsal noise",
        witnesses=["Ren Carver"],
    )
    out = retrieve_witnessed_episodic("bass rehearsal", None, "Ren Carver", limit=3)
    assert out == []
