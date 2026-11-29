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
        "Kim and Scott argued in the garage.",
        witnesses=["Kim Pine", "Scott Pilgrim"],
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
    assert stored == ["Kim Pine", "Scott Pilgrim"]


def test_witnesses_from_context():
    ctx = {
        "characters": [
            {"name": "Kim Pine"},
            {"name": "Scott Pilgrim"},
        ],
    }
    assert witnesses_from_context(ctx) == ["Kim Pine", "Scott Pilgrim"]


def test_live_roster_witnesses_ignores_stale_turn_pin():
    """Prior-turn _turn_witnesses must not latch onto persist/spawn refresh."""
    ctx = {
        "characters": [
            {"name": "Jack Doyle"},
            {"name": "Kim Pine"},
        ],
        "_turn_witnesses": ["Jack Doyle", "Kim Pine"],
    }
    assert witnesses_from_context(ctx) == ["Jack Doyle", "Kim Pine"]
    # Cast grows (spawn) then shrinks — live roster follows characters, not the pin.
    ctx["characters"].append({"name": "Scott Pilgrim"})
    assert live_roster_witnesses(ctx) == ["Jack Doyle", "Kim Pine", "Scott Pilgrim"]
    assert witnesses_from_context(ctx) == ["Jack Doyle", "Kim Pine"]  # pin still stale
    ctx["characters"] = [
        {"name": "Jack Doyle"},
        {"name": "Knives Chau"},
        {"name": "Stephen Stills"},
    ]
    assert live_roster_witnesses(ctx) == ["Jack Doyle", "Knives Chau", "Stephen Stills"]
    # Persist path refreshes the pin from live roster.
    ctx["_turn_witnesses"] = live_roster_witnesses(ctx)
    assert witnesses_from_context(ctx) == ["Jack Doyle", "Knives Chau", "Stephen Stills"]


def test_witnessed_bm25_hides_events_from_non_witnesses():
    log_event(
        7,
        1,
        "turn",
        "Kim secret kitchen betrayal argument",
        witnesses=["Kim Pine"],
    )
    kim_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret",
        7,
        "Kim Pine",
        limit=5,
    )
    maki_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret",
        7,
        "Maki Zenin",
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
        "Maki Zenin",
        limit=5,
    )
    assert len(hits) >= 1


def test_filter_extractions_blocks_off_witness_attribute():
    extractions = [
        {
            "type": "attribute",
            "entity": "Maki Zenin",
            "attribute": "status.mood",
            "new_value": "angry",
        },
    ]
    out = filter_extractions_by_witnesses(extractions, ["Kim Pine"])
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
    blocked = filter_extractions_by_witnesses(extractions, ["Kim Pine"])
    assert blocked[0].get("flag") == "witness_blocked"

    allowed = filter_extractions_by_witnesses(
        extractions, ["Kim Pine"], exempt_entities=["The Vault"]
    )
    assert allowed[0].get("flag") != "witness_blocked"


def test_filter_extractions_allows_relation_from_witness():
    extractions = [
        {
            "type": "relation",
            "subject": "Kim Pine",
            "predicate": "hostile_toward",
            "object": "Maki Zenin",
        },
    ]
    out = filter_extractions_by_witnesses(extractions, ["Kim Pine"])
    assert out[0].get("flag") != "witness_blocked"


def test_retrieve_witnessed_episodic_per_npc():
    log_event(
        9,
        3,
        "turn",
        "Scott Pilgrim bass rehearsal noise",
        witnesses=["Scott Pilgrim"],
    )
    scott = retrieve_witnessed_episodic(
        "bass rehearsal scott",
        9,
        "Scott Pilgrim",
        limit=3,
    )
    kim = retrieve_witnessed_episodic(
        "bass rehearsal scott",
        9,
        "Kim Pine",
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
        "Kim Pine sarcastic drumstick practice rehearsal garage",
        witnesses=["Kim Pine"],
    )
    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
            {
                "name": "Kim Pine",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
            },
        ],
        "history": [],
        "memory_session_id": "11",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Kim drumstick practice rehearsal in the garage?")
    assert "Kim Pine" in prompt
    assert "Witnessed memory" in prompt or "drumstick" in prompt.lower()


def test_build_decision_prompt_omits_private_memory_with_two_npcs():
    from engine.context import build_decision_prompt

    log_event(
        12,
        4,
        "turn",
        "Kim Pine sarcastic drumstick practice rehearsal garage",
        witnesses=["Kim Pine"],
    )
    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
            {
                "name": "Kim Pine",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
            },
            {
                "name": "Ramona Flowers",
                "goals": [],
                "state": {},
                "personality": "Cool and distant.",
            },
        ],
        "history": [],
        "memory_session_id": "12",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Kim drumstick practice rehearsal in the garage?")
    assert "Kim Pine" in prompt
    assert "Ramona Flowers" in prompt
    assert "Witnessed memory" not in prompt


def test_build_decision_prompt_omits_secrets_with_two_npcs():
    from engine.context import build_decision_prompt

    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
            {
                "name": "Kim Pine",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
                "secrets": [
                    {
                        "id": "kim-watchword",
                        "body": "cinder-nine is Kim's private watchword",
                        "audiences": ["Kim Pine"],
                    }
                ],
            },
            {
                "name": "Ramona Flowers",
                "goals": [],
                "state": {},
                "personality": "Cool and distant.",
            },
        ],
        "history": [],
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Kim, cover me.")
    assert "Kim Pine" in prompt
    assert "Ramona Flowers" in prompt
    assert "cinder-nine" not in prompt.lower()
    assert "Private knowledge" not in prompt


def test_build_decision_prompt_includes_secret_for_one_npc():
    from engine.context import build_decision_prompt

    ctx = {
        "scene": "Garage",
        "user_character": "scott",
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
            {
                "name": "Kim Pine",
                "goals": [],
                "state": {},
                "personality": "Sarcastic drummer.",
                "secrets": [
                    {
                        "id": "kim-watchword",
                        "body": "cinder-nine is Kim's private watchword",
                        "audiences": ["Kim Pine"],
                    }
                ],
            },
        ],
        "history": [],
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "Kim, cover me.")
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
    assert event_is_scene_public(["Scott Pilgrim"], scene) is False


def test_event_is_scene_public_keeps_shared_plant_when_cast_grows():
    """Jack+Kim plant stays Lane-B public after Scott arrives; Kim-only does not."""
    from engine.witness_utils import event_is_scene_public

    grown = ["Jack Doyle", "Kim Pine", "Scott Pilgrim"]
    assert event_is_scene_public(["Jack Doyle", "Kim Pine"], grown) is True
    assert event_is_scene_public(["Kim Pine"], grown) is False
    assert event_is_scene_public(["Jack Doyle", "Kim Pine", "Scott Pilgrim"], grown) is True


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
    """Jack+Kim plum-wire plant must survive Scott joining the scene."""
    log_event(
        51,
        3,
        "turn",
        'Jack told Kim the meet code is plum-wire and the passphrase is zx9q-blade.',
        witnesses=["Jack Doyle", "Kim Pine"],
    )
    log_event(
        51,
        4,
        "turn",
        "Kim muttered a private aside about the heater with nobody else listening.",
        witnesses=["Kim Pine"],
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
        scene_names=["Jack Doyle", "Kim Pine", "Scott Pilgrim"],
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
    """When Kim leaves, Jack+Kim plant is not Lane-B public; debug shows the filter."""
    log_event(
        52,
        3,
        "turn",
        'Jack told Kim the meet code is plum-wire and the passphrase is zx9q-blade.',
        witnesses=["Jack Doyle", "Kim Pine"],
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
        scene_names=["Jack Doyle", "Knives Chau"],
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
        "Kim was told the meet code is plum-wire and the passphrase is zx9q-blade.",
        witnesses=[],
    )
    log_event(
        41,
        3,
        "turn",
        "Kim was told the meet code is plum-wire with Jack listening.",
        witnesses=["Kim Pine", "Jack Doyle"],
    )
    hits = retrieve_memory_context(
        "What meet code did I give you plum-wire",
        session_id=41,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=20,
        scene_names=["Kim Pine", "Jack Doyle"],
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
        "Kim secret kitchen betrayal argument empty witnesses",
        witnesses=[],
    )
    kim_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret empty",
        21,
        "Kim Pine",
        limit=5,
    )
    maki_hits = search_events_bm25_witnessed(
        "kitchen betrayal kim secret empty",
        21,
        "Maki Zenin",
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
        "Maki Zenin",
        limit=5,
    )
    assert len(hits) >= 1
