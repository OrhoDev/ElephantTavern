"""Epistemic memory isolation — witnesses_json, witnessed retrieval, analyst gating."""

from __future__ import annotations

import json

import engine.memory_store as ms
from engine.memory.retrieval import (
    query_relations_recursive,
    retrieve_memory_context,
    retrieve_witnessed_episodic,
    search_events_bm25_witnessed,
)
from engine.memory_store import create_entity, log_event, set_relation
from engine.witness_utils import (
    filter_extractions_by_witnesses,
    live_roster_witnesses,
    witnesses_from_context,
)


def test_log_event_persists_witnesses_json():
    event_id = log_event(
        42,
        1,
        "turn",
        "Ren and Mira argued in the garage.",
        witnesses=["Ren Carver", "Mira Ashford"],
    )
    conn = ms._connect()
    try:
        row = conn.execute(
            "SELECT witnesses_json FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    stored = json.loads(row["witnesses_json"])
    assert stored == ["Mira Ashford", "Ren Carver"]


def test_witnesses_from_context():
    ctx = {
        "characters": [
            {"name": "Ren Carver"},
            {"name": "Mira Ashford"},
        ],
    }
    assert witnesses_from_context(ctx) == ["Mira Ashford", "Ren Carver"]


def test_live_roster_witnesses_ignores_stale_turn_pin():
    """Prior-turn _turn_witnesses must not latch onto persist/spawn refresh."""
    ctx = {
        "characters": [
            {"name": "Jordan Reed"},
            {"name": "Ren Carver"},
        ],
        "_turn_witnesses": ["Jordan Reed", "Ren Carver"],
    }
    assert witnesses_from_context(ctx) == ["Jordan Reed", "Ren Carver"]
    # Cast grows (spawn) then shrinks — live roster follows characters, not the pin.
    ctx["characters"].append({"name": "Mira Ashford"})
    assert live_roster_witnesses(ctx) == ["Jordan Reed", "Mira Ashford", "Ren Carver"]
    assert witnesses_from_context(ctx) == ["Jordan Reed", "Ren Carver"]  # pin still stale
    ctx["characters"] = [
        {"name": "Jordan Reed"},
        {"name": "Young Courier"},
        {"name": "Toll Clerk"},
    ]
    assert live_roster_witnesses(ctx) == ["Jordan Reed", "Toll Clerk", "Young Courier"]
    # Persist path refreshes the pin from live roster.
    ctx["_turn_witnesses"] = live_roster_witnesses(ctx)
    assert witnesses_from_context(ctx) == ["Jordan Reed", "Toll Clerk", "Young Courier"]


def test_witnessed_bm25_hides_events_from_non_witnesses():
    log_event(
        7,
        1,
        "turn",
        "Ren secret kitchen betrayal argument",
        witnesses=["Ren Carver"],
    )
    kim_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret",
        7,
        "Ren Carver",
        limit=5,
    )
    maki_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret",
        7,
        "Guild Officer Kesh",
        limit=5,
    )
    assert len(kim_hits) >= 1
    assert len(maki_hits) == 0


def test_legacy_null_witnesses_visible_to_all():
    conn = ms._connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO events (session_id, turn_number, type, content, witnesses_json, created_at)
            VALUES (7, 2, 'turn', 'legacy open kitchen secret meeting', NULL, 0)
            """
        )
        row_id = cur.lastrowid
        conn.execute(
            "INSERT INTO events_fts(rowid, content) VALUES (?, ?)",
            (row_id, "legacy open kitchen secret meeting"),
        )
        conn.commit()
    finally:
        conn.close()

    hits = search_events_bm25_witnessed(
        "legacy kitchen secret meeting",
        7,
        "Guild Officer Kesh",
        limit=5,
    )
    assert len(hits) >= 1


def test_filter_extractions_blocks_off_witness_attribute():
    extractions = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "status.mood",
            "new_value": "angry",
        },
    ]
    out = filter_extractions_by_witnesses(extractions, ["Ren Carver"])
    assert out[0].get("flag") == "witness_blocked"
    assert out[0].get("committed") is False


def test_filter_extractions_allows_state_on_scene_objects():
    """Places and objects cannot 'witness' a scene, so they must not be gated on it."""
    extractions = [
        {
            "type": "attribute",
            "entity": "The Vault",
            "attribute": "status.condition",
            "new_value": "sealed",
        },
    ]
    blocked = filter_extractions_by_witnesses(extractions, ["Ren Carver"])
    assert blocked[0].get("flag") == "witness_blocked"

    allowed = filter_extractions_by_witnesses(
        extractions, ["Ren Carver"], exempt_entities=["The Vault"]
    )
    assert allowed[0].get("flag") != "witness_blocked"


def test_filter_extractions_allows_relation_from_witness():
    extractions = [
        {
            "type": "relation",
            "subject": "Ren Carver",
            "predicate": "hostile_toward",
            "object": "Guild Officer Kesh",
        },
    ]
    out = filter_extractions_by_witnesses(extractions, ["Ren Carver"])
    assert out[0].get("flag") != "witness_blocked"


def test_retrieve_witnessed_episodic_per_npc():
    log_event(
        9,
        3,
        "turn",
        "Mira Ashford bass rehearsal noise",
        witnesses=["Mira Ashford"],
    )
    scott = retrieve_witnessed_episodic(
        "bass rehearsal mira",
        9,
        "Mira Ashford",
        limit=3,
    )
    kim = retrieve_witnessed_episodic(
        "bass rehearsal mira",
        9,
        "Ren Carver",
        limit=3,
    )
    assert len(scott) >= 1
    assert len(kim) == 0


def test_build_decision_prompt_includes_witnessed_memory():
    from engine.context import build_decision_prompt

    log_event(
        11,
        4,
        "turn",
        "Ren Carver sarcastic drumstick practice rehearsal garage",
        witnesses=["Ren Carver"],
    )
    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Mira Ashford", "character_id": "scott", "state": {}},
            {
                "name": "Ren Carver",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
            },
        ],
        "history": [],
        "memory_session_id": "11",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Ren drumstick practice rehearsal in the garage?")
    assert "Ren Carver" in prompt
    assert "Witnessed memory" in prompt or "drumstick" in prompt.lower()


def test_build_decision_prompt_omits_private_memory_with_two_npcs():
    from engine.context import build_decision_prompt

    log_event(
        12,
        4,
        "turn",
        "Ren Carver sarcastic drumstick practice rehearsal garage",
        witnesses=["Ren Carver"],
    )
    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Mira Ashford", "character_id": "scott", "state": {}},
            {
                "name": "Ren Carver",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
            },
            {
                "name": "Sera Voss",
                "goals": [],
                "state": {},
                "personality": "Cool and distant.",
            },
        ],
        "history": [],
        "memory_session_id": "12",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Ren drumstick practice rehearsal in the garage?")
    assert "Ren Carver" in prompt
    assert "Sera Voss" in prompt
    assert "Witnessed memory" not in prompt


def test_build_decision_prompt_omits_secrets_with_two_npcs():
    from engine.context import build_decision_prompt

    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Mira Ashford", "character_id": "scott", "state": {}},
            {
                "name": "Ren Carver",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
                "secrets": [
                    {
                        "id": "kim-watchword",
                        "body": "cinder-nine is Ren's private watchword",
                        "audiences": ["Ren Carver"],
                    }
                ],
            },
            {
                "name": "Sera Voss",
                "goals": [],
                "state": {},
                "personality": "Cool and distant.",
            },
        ],
        "history": [],
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Ren, cover me.")
    assert "Ren Carver" in prompt
    assert "Sera Voss" in prompt
    assert "cinder-nine" not in prompt.lower()
    assert "Private knowledge" not in prompt


def test_build_decision_prompt_includes_secret_for_one_npc():
    from engine.context import build_decision_prompt

    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Mira Ashford", "character_id": "scott", "state": {}},
            {
                "name": "Ren Carver",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
                "secrets": [
                    {
                        "id": "kim-watchword",
                        "body": "cinder-nine is Ren's private watchword",
                        "audiences": ["Ren Carver"],
                    }
                ],
            },
        ],
        "history": [],
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Ren, cover me.")
    assert "cinder-nine" in prompt.lower()


def test_event_is_scene_public_aside_vs_full_scene():
    from engine.witness_utils import event_is_scene_public

    scene = ["Jordan Reed", "Mira Ashford"]
    assert event_is_scene_public(None, scene) is True
    assert event_is_scene_public([], scene) is False
    # Aside: Jordan-only while Mira is on stage stays private to narrator.
    assert event_is_scene_public(["Jordan Reed"], scene) is False
    assert event_is_scene_public(["Jordan Reed", "Mira Ashford"], scene) is True
    assert event_is_scene_public('["Jordan Reed"]', scene) is False
    # Solo on stage: the only present person witnessed → public for that scene.
    assert event_is_scene_public(["Jordan Reed"], ["Jordan Reed"]) is True
    # No overlap with current scene → private.
    assert event_is_scene_public(["Mira Ashford"], scene) is False


def test_event_is_scene_public_keeps_shared_plant_when_cast_grows():
    """Jordan+Ren plant stays Lane-B public after Mira arrives; Ren-only does not."""
    from engine.witness_utils import event_is_scene_public

    grown = ["Jordan Reed", "Ren Carver", "Mira Ashford"]
    assert event_is_scene_public(["Jordan Reed", "Ren Carver"], grown) is True
    assert event_is_scene_public(["Ren Carver"], grown) is False
    assert event_is_scene_public(["Jordan Reed", "Ren Carver", "Mira Ashford"], grown) is True


def test_narrator_lane_b_keeps_shared_plant_drops_private_aside():
    log_event(
        31,
        4,
        "turn",
        "Jordan whispered the watchword cinder-nine at the inner wicket alone.",
        witnesses=["Jordan Reed"],
    )
    log_event(
        31,
        5,
        "turn",
        "Mira and Jordan argued about Guild tolls in the chapel yard.",
        witnesses=["Jordan Reed", "Mira Ashford"],
    )
    hits = retrieve_memory_context(
        "watchword cinder-nine Guild tolls chapel",
        session_id=31,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=12,
        scene_names=["Jordan Reed", "Mira Ashford"],
    )
    turns = []
    for row in hits:
        try:
            turns.append(int(row.get("turn_number") or 0))
        except (TypeError, ValueError):
            continue
    # Private aside stays off shared narrator; full-scene chapel beat stays.
    assert 4 not in turns
    assert 5 in turns


def test_narrator_lane_b_keeps_meet_code_plant_after_cast_grows():
    """Jordan+Ren plum-wire plant must survive Mira joining the scene."""
    log_event(
        51,
        3,
        "turn",
        'Jordan told Ren the meet code is plum-wire and the passphrase is zx9q-blade.',
        witnesses=["Jordan Reed", "Ren Carver"],
    )
    log_event(
        51,
        4,
        "turn",
        "Ren muttered a private aside about the heater with nobody else listening.",
        witnesses=["Ren Carver"],
    )
    debug = {}
    hits = retrieve_memory_context(
        "What meet code did I just give you? plum-wire",
        session_id=51,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=20,
        scene_names=["Jordan Reed", "Ren Carver", "Mira Ashford"],
        out_debug=debug,
    )
    turns = []
    blob = ""
    for row in hits:
        try:
            turns.append(int(row.get("turn_number") or 0))
        except (TypeError, ValueError):
            continue
        blob += " " + str(row.get("content") or row.get("snippet") or "")
    assert 3 in turns
    assert 4 not in turns
    assert "plum-wire" in blob.lower()
    # Pre-filter counts are recorded even when the kept pool is non-empty.
    assert int(debug.get("bm25_pre_filter") or 0) >= 1
    assert "witness_dropped" in debug


def test_meet_code_plant_hidden_when_co_witness_absent_reports_witness_dropped():
    """When Ren leaves, Jordan+Ren plant is not Lane-B public; debug shows the filter."""
    log_event(
        52,
        3,
        "turn",
        'Jordan told Ren the meet code is plum-wire and the passphrase is zx9q-blade.',
        witnesses=["Jordan Reed", "Ren Carver"],
    )
    debug = {}
    hits = retrieve_memory_context(
        "First meet code only — the original truck one plum-wire",
        session_id=52,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=20,
        scene_names=["Jordan Reed", "Young Courier"],
        out_debug=debug,
    )
    turns = [
        int(row.get("turn_number") or 0)
        for row in hits
        if str(row.get("turn_number") or "").strip().isdigit()
        or isinstance(row.get("turn_number"), int)
    ]
    assert 3 not in turns
    assert int(debug.get("bm25_pre_filter") or 0) >= 1
    assert int(debug.get("witness_dropped") or 0) >= 1
    assert int(debug.get("bm25_candidates") or 0) == 0


def test_empty_witness_plant_zeroed_for_narrator_lane(tmp_path, monkeypatch):
    """Indexed plant with witnesses=[] must not surface as scene-public."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ms.ensure_schema()
    log_event(
        41,
        2,
        "turn",
        "Ren was told the meet code is plum-wire and the passphrase is zx9q-blade.",
        witnesses=[],
    )
    log_event(
        41,
        3,
        "turn",
        "Ren was told the meet code is plum-wire with Jordan listening.",
        witnesses=["Ren Carver", "Jordan Reed"],
    )
    hits = retrieve_memory_context(
        "What meet code did I give you plum-wire",
        session_id=41,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=20,
        scene_names=["Ren Carver", "Jordan Reed"],
    )
    turns = []
    blob = ""
    for row in hits:
        try:
            turns.append(int(row.get("turn_number") or 0))
        except (TypeError, ValueError):
            continue
        blob += " " + str(row.get("content") or row.get("snippet") or "")
    assert 2 not in turns
    assert 3 in turns
    assert "plum-wire" in blob.lower()


def test_empty_array_witnesses_are_nobody(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ms.ensure_schema()
    log_event(
        21,
        1,
        "turn",
        "Ren secret kitchen betrayal argument empty witnesses",
        witnesses=[],
    )
    kim_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret empty",
        21,
        "Ren Carver",
        limit=5,
    )
    maki_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret empty",
        21,
        "Guild Officer Kesh",
        limit=5,
    )
    assert len(kim_hits) == 0
    assert len(maki_hits) == 0


def test_legacy_null_witnesses_visible_on_temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ms.ensure_schema()
    conn = ms._connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO events (session_id, turn_number, type, content, witnesses_json, created_at)
            VALUES (22, 2, 'turn', 'legacy open kitchen secret meeting temp', NULL, 0)
            """
        )
        row_id = cur.lastrowid
        conn.execute(
            "INSERT INTO events_fts(rowid, content) VALUES (?, ?)",
            (row_id, "legacy open kitchen secret meeting temp"),
        )
        conn.commit()
    finally:
        conn.close()
    hits = search_events_bm25_witnessed(
        "legacy kitchen secret meeting temp",
        22,
        "Guild Officer Kesh",
        limit=5,
    )
    assert len(hits) >= 1
