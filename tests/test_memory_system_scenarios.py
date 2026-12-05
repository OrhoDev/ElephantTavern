"""Whole-system memory scenarios: lanes, witnesses, isolation, recall, secrets.

These cases seed one playthrough and then ask every consumer of that playthrough
for the same beat. Unit tests already cover each helper; this file checks that
they still agree when they share one SQLite graph.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

from engine.context import _build_active_relations_block, _build_scene_social_map
from engine.memory.policy import enable_event_sourced_mode
from engine.memory.retrieval import (
    filter_episodic_hits_for_prompt,
    recall_hits_for_prompt,
    retrieve_memory_context,
    retrieve_witnessed_episodic,
    search_events_bm25,
)
from engine.memory_store import (
    create_entity,
    log_event,
    normalize_memory_event_id,
    replace_turn_episodic_event,
    set_relation,
)
from engine.secrets import intent_secret_lines_for_npc, narrator_secret_lines, record_discovery
from engine.session_store import persist_session, search_session_turns

COSTCO_OATH = "Crossing Gate coffee betrayal oath sealed the pact"
KITCHEN_WHISPER = "Ren whispered the eviction notice over the Ethiopian blend."
PUBLIC_TURN = (
    "Player: I bought the Ethiopian blend at Crossing Gate.\n"
    "Narrator: Ren took the cup without thanking him."
)
PRIVATE_TURN = (
    "Player: What is going on with the lease?\n"
    "Narrator: Ren whispered the eviction notice. Mira was not in the kitchen."
)
OTHER_SAVE_TURN = (
    "Player: I also bought Ethiopian blend.\n"
    "Narrator: A different Mira in a different save spilled it."
)
DM_TURN = (
    "Player: Just passing through.\n"
    "Narrator: Nyx asked for papers in the alley."
)
MEMO = "A well-meaning prairie transplant who talks too much, but at least he bought the Ethiopian blend."
EVICTION_BODY = "Received an eviction notice yesterday for unpaid rent."


def _persist(save_id: str, world: str, turn_log: list) -> None:
    persist_session(
        {
            "metadata": {
                "session_id": save_id,
                "world": world,
                "label": save_id,
                "created_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat(),
            },
            "context": {"world": world, "scene": "Kitchen"},
            "turn_log": turn_log,
        }
    )


def _kitchen_world():
    """One world save with a public Crossing Gate beat and a Ren-only kitchen beat."""
    save_id = "scenario-kitchen"
    sid = normalize_memory_event_id(save_id)
    kim = create_entity("Ren Carver", "character", world_id="scenario_world")
    scott = create_entity("Mira Ashford", "character", world_id="scenario_world")
    jack = create_entity("Jordan Reed", "character", world_id="scenario_world")
    set_relation(
        kim,
        "tolerates",
        jack,
        strength=0.7,
        valence="complex",
        memo=MEMO,
        session_id=sid,
    )
    log_event(
        sid,
        4,
        "milestone",
        COSTCO_OATH,
        is_milestone=True,
        witnesses=["Ren Carver", "Mira Ashford", "Jordan Reed"],
    )
    replace_turn_episodic_event(
        sid,
        4,
        PUBLIC_TURN,
        witnesses=["Ren Carver", "Mira Ashford", "Jordan Reed"],
    )
    replace_turn_episodic_event(
        sid,
        5,
        PRIVATE_TURN,
        # Solo Ren aside — must stay private when Mira (or Jordan) is also on stage.
        witnesses=["Ren Carver"],
    )
    _persist(
        save_id,
        "scenario_world",
        [
            {
                "turn": 4,
                "user_input": "I bought the Ethiopian blend at Crossing Gate",
                "panels": [{"type": "narration", "text": "Ren took the cup without thanking him."}],
            },
            {
                "turn": 5,
                "user_input": "What is going on with the lease?",
                "panels": [
                    {
                        "type": "narration",
                        "text": "Ren whispered the eviction notice. Mira was not in the kitchen.",
                    }
                ],
            },
        ],
    )
    return {
        "save_id": save_id,
        "sid": sid,
        "kim": kim,
        "scott": scott,
        "jack": jack,
    }


def _other_save():
    save_id = "scenario-other"
    sid = normalize_memory_event_id(save_id)
    replace_turn_episodic_event(
        sid,
        1,
        OTHER_SAVE_TURN,
        witnesses=["Mira Ashford"],
    )
    _persist(
        save_id,
        "other_world",
        [
            {
                "turn": 1,
                "user_input": "I also bought Ethiopian blend",
                "panels": [{"type": "narration", "text": "A different Mira spilled it."}],
            }
        ],
    )
    return sid


def _dm_sandbox():
    save_id = "scenario-dm"
    ctx = {
        "memory_session_id": save_id,
        "memory_isolated": True,
        "chat_mode": "character_dm",
        "sandbox_world_id": "dm_scenario",
    }
    enable_event_sourced_mode(ctx)
    sid = normalize_memory_event_id(save_id, ctx)
    replace_turn_episodic_event(
        sid,
        1,
        DM_TURN,
        witnesses=["Nyx", "Jordan"],
    )
    persist_session(
        {
            "metadata": {
                "session_id": save_id,
                "world": "dm_scenario",
                "chat_mode": "character_dm",
                "label": "Nyx",
            },
            "context": ctx,
            "turn_log": [
                {
                    "turn": 1,
                    "user_input": "Just passing through.",
                    "panels": [{"type": "dialogue", "text": "Nyx asked for papers in the alley."}],
                }
            ],
        }
    )
    return sid


def _secret_ctx(*, isolated=False, discoveries=None):
    sm = type(
        "SM",
        (),
        {
            "secrets": [
                {
                    "id": "eviction",
                    "body": EVICTION_BODY,
                    "audiences": ["Ren Carver"],
                }
            ],
            "characters": {},
            "world_name": "scenario_world",
            "config": {},
        },
    )()
    ctx = {
        "state_manager": sm,
        "characters": [
            {"name": "Jordan Reed", "character_id": "jack", "state": {}},
            {"name": "Ren Carver", "character_id": "kim", "state": {}},
            {"name": "Mira Ashford", "character_id": "scott", "state": {}},
        ],
        "user_character": "jack",
        "scene": "Kitchen",
        "memory_isolated": isolated,
        "memory_session_id": "scenario-kitchen",
    }
    if discoveries:
        ctx["_secret_discoveries"] = discoveries
    return ctx


def test_kitchen_playthrough_pointer_witness_recall_and_memo():
    kitchen = _kitchen_world()
    sid = kitchen["sid"]
    scene = ["Ren Carver", "Mira Ashford", "Jordan Reed"]

    bm25 = search_events_bm25("Crossing Gate coffee betrayal oath", session_id=sid, limit=8)
    assert any(str(h.get("type") or "") == "milestone" for h in bm25)

    turn_id = next(
        int(h["id"])
        for h in filter_episodic_hits_for_prompt(bm25).values()
        if int(h.get("turn_number") or 0) == 4
    )
    semantic = [
        {
            "id": turn_id + 900000,
            "type": "turn",
            "session_id": sid,
            "turn_number": 4,
            "content": PUBLIC_TURN,
            "witnesses_json": '["Ren Carver", "Mira Ashford", "Jordan Reed"]',
        }
    ]
    debug = {}
    with patch("engine.memory.retrieval.search_events_semantic", return_value=semantic):
        hits = retrieve_memory_context(
            "Crossing Gate coffee betrayal oath",
            session_id=sid,
            include_graph=False,
            total_limit=8,
            limit_per_source=8,
            out_debug=debug,
            scene_names=scene,
        )
    injectable = filter_episodic_hits_for_prompt(hits)
    assert 4 in injectable
    assert "Ethiopian blend" in injectable[4]["content"]
    assert "betrayal oath" not in injectable[4]["content"]
    assert "eviction notice" not in injectable[4]["content"]
    assert any(str(h.get("source") or "") == "fused" for h in hits)

    scott_scene = retrieve_memory_context(
        "eviction notice lease kitchen",
        session_id=sid,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Ren Carver", "Mira Ashford", "Jordan Reed"],
    )
    scott_quotes = " ".join(str(h.get("content") or "") for h in scott_scene)
    assert "eviction notice" not in scott_quotes

    # Ren alone on stage may recall her own aside; extras on stage keep it private.
    kim_alone_scene = retrieve_memory_context(
        "eviction notice lease kitchen",
        session_id=sid,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Ren Carver"],
    )
    kim_inject = filter_episodic_hits_for_prompt(kim_alone_scene)
    assert 5 in kim_inject
    assert "eviction notice" in kim_inject[5]["content"]

    kim_wit = retrieve_witnessed_episodic("eviction notice", sid, "Ren Carver", limit=5)
    scott_wit = retrieve_witnessed_episodic("eviction notice", sid, "Mira Ashford", limit=5)
    assert 5 in filter_episodic_hits_for_prompt(kim_wit)
    assert 5 not in filter_episodic_hits_for_prompt(scott_wit)

    recall = recall_hits_for_prompt(
        "scenario-kitchen",
        "Ethiopian blend",
        memory_session_id=sid,
        scene_names=scene,
        injectable_turns={4},
        limit=8,
    )
    recall_text = " ".join(str(h.get("snippet") or h.get("content") or "") for h in recall)
    assert "The oath was already live" not in recall_text
    assert 4 not in {int(h.get("turn_no") or h.get("turn_number") or 0) for h in recall}

    chars = [
        {
            "name": "Jordan Reed",
            "character_id": "jack",
            "state": {"relationships": {"Ren Carver": "Roommate"}},
        },
        {
            "name": "Ren Carver",
            "character_id": "kim",
            "state": {"relationships": {"Jordan Reed": "Roommate / Handler"}},
        },
        {"name": "Mira Ashford", "character_id": "scott", "state": {}},
    ]
    ctx = {
        "user_character": "jack",
        "memory_session_id": kitchen["save_id"],
        "characters": chars,
        "scene": "Kitchen",
        "state_manager": type("SM", (), {"world_name": "scenario_world", "config": {}})(),
    }
    smap = _build_scene_social_map(ctx)
    assert MEMO in smap
    assert "Roommate / Handler" not in smap
    # Both endpoints are in the scene, so the social map owns the edge alone.
    rel_block = _build_active_relations_block(ctx)
    assert MEMO not in rel_block


def test_other_save_and_unscoped_retrieve_do_not_leak_kitchen():
    kitchen = _kitchen_world()
    other = _other_save()

    kitchen_hits = retrieve_memory_context(
        "Ethiopian blend",
        session_id=kitchen["sid"],
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Ren Carver", "Mira Ashford", "Jordan Reed"],
    )
    kitchen_text = " ".join(str(h.get("content") or "") for h in kitchen_hits)
    assert "different save" not in kitchen_text
    assert "Ethiopian blend" in kitchen_text

    other_hits = retrieve_memory_context(
        "Ethiopian blend",
        session_id=other,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Mira Ashford"],
    )
    other_text = " ".join(str(h.get("content") or "") for h in other_hits)
    assert "different save" in other_text
    assert "Ren took the cup" not in other_text

    unscoped = retrieve_memory_context(
        "Ethiopian blend",
        session_id=None,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
    )
    assert unscoped == []

    raw_bm25 = search_events_bm25("Ethiopian blend", session_id=None, limit=20)
    sessions = {int(h.get("session_id") or 0) for h in raw_bm25}
    assert kitchen["sid"] in sessions
    assert other in sessions


def test_character_dm_sandbox_does_not_share_world_beats():
    kitchen = _kitchen_world()
    dm = _dm_sandbox()

    world_hits = retrieve_memory_context(
        "papers alley Nyx",
        session_id=kitchen["sid"],
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Ren Carver", "Mira Ashford", "Jordan Reed"],
    )
    assert not any("Nyx" in str(h.get("content") or "") for h in world_hits)

    dm_hits = retrieve_memory_context(
        "Ethiopian blend Crossing Gate",
        session_id=dm,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Nyx", "Jordan"],
    )
    assert not any("Ren took the cup" in str(h.get("content") or "") for h in dm_hits)

    nyx = retrieve_memory_context(
        "papers alley",
        session_id=dm,
        include_graph=False,
        total_limit=8,
        limit_per_source=8,
        scene_names=["Nyx", "Jordan"],
    )
    assert any("Nyx asked for papers" in str(h.get("content") or "") for h in nyx)


def test_guarded_secret_stays_out_of_episodic_and_intent():
    kitchen = _kitchen_world()
    ctx = _secret_ctx()
    narrator = narrator_secret_lines(ctx)
    assert "Guarded secrets" in narrator
    assert EVICTION_BODY not in narrator
    assert "private fact the player does not" in narrator

    intent = intent_secret_lines_for_npc(
        ctx,
        {"name": "Mira Ashford", "character_id": "scott"},
    )
    assert EVICTION_BODY not in (intent or "")

    hits = retrieve_memory_context(
        "Crossing Gate coffee",
        session_id=kitchen["sid"],
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        scene_names=["Ren Carver", "Mira Ashford", "Jordan Reed"],
    )
    blob = " ".join(str(h.get("content") or "") for h in hits)
    assert EVICTION_BODY not in blob

    record_discovery(ctx, "eviction", "Jordan Reed")
    known = narrator_secret_lines(ctx)
    assert EVICTION_BODY in known
    assert "Known secrets" in known


def test_recall_drops_turns_with_no_events_row():
    save_id = "scenario-orphan-recall"
    sid = normalize_memory_event_id(save_id)
    _persist(
        save_id,
        "scenario_world",
        [
            {
                "turn": 9,
                "user_input": "I bought Ethiopian blend",
                "panels": [{"type": "narration", "text": "Nobody wrote an events row."}],
            }
        ],
    )
    fts = search_session_turns(save_id, "Ethiopian blend", limit=5)
    assert fts
    public = recall_hits_for_prompt(
        save_id,
        "Ethiopian blend",
        memory_session_id=sid,
        scene_names=["Ren Carver"],
        injectable_turns=set(),
        limit=5,
    )
    assert public == []


def test_session_recall_quotes_events_not_fts_snippet():
    kitchen = _kitchen_world()
    hits = search_session_turns("scenario-kitchen", "Ethiopian blend", limit=5)
    bodies = [str(h.get("snippet") or h.get("content") or "") for h in hits]
    assert any("Ren took the cup" in body or "Ethiopian blend" in body for body in bodies)
    recall = recall_hits_for_prompt(
        "scenario-kitchen",
        "Ethiopian blend",
        memory_session_id=kitchen["sid"],
        scene_names=["Ren Carver", "Mira Ashford", "Jordan Reed"],
        injectable_turns=set(),
        limit=8,
    )
    joined = " ".join(str(h.get("snippet") or h.get("content") or "") for h in recall)
    assert "betrayal oath" not in joined
    assert "Ren took the cup" in joined or "Ethiopian blend" in joined
