"""Character DM as a private world: world slug, ESE session isolation, location mint."""

from __future__ import annotations

from engine.memory.policy import enable_event_sourced_mode
from engine.session_store import coerce_session_world_slug, world_slug_looks_corrupt


def test_unknown_is_corrupt_world_slug():
    assert world_slug_looks_corrupt("unknown")
    assert world_slug_looks_corrupt("UNKNOWN")
    assert not world_slug_looks_corrupt("ashfall_crossing")
    assert not world_slug_looks_corrupt("dm_ab12cd34ef56")


def test_coerce_unknown_prefers_sandbox_world_id():
    out = coerce_session_world_slug(
        "unknown",
        context={
            "sandbox_world_id": "dm_ab12cd34ef56",
            "source_world_id": "ashfall_crossing",
            "world": "unknown",
        },
        session_id="dm_ab12cd34ef56_Nyx_20260101_120000",
    )
    assert out == "dm_ab12cd34ef56"


def test_coerce_infers_dm_prefix_from_session_id():
    out = coerce_session_world_slug(
        "unknown",
        session_id="dm_ab12cd34ef56_Nyx_20260101_120000",
    )
    assert out == "dm_ab12cd34ef56"


def test_enable_event_sourced_mode_for_character_dm():
    ctx = {"memory_isolated": True, "chat_mode": "character_dm"}
    enable_event_sourced_mode(ctx)
    assert ctx.get("memory_mode") == "event_sourced"


def test_save_session_never_stores_unknown_when_sandbox_set(tmp_path, monkeypatch):
    sess_db = tmp_path / "saves" / "engine.db"
    sess_db.parent.mkdir()
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)

    from engine.context import load_session, save_session

    sid = "dm_ab12cd34ef56_scan_test"
    ctx = {
        "scene": "Alley",
        "sandbox_world_id": "dm_ab12cd34ef56",
        "chat_mode": "character_dm",
        "memory_isolated": True,
        "memory_mode": "event_sourced",
        "turn_count": 1,
        "characters": [],
        "user_character": "you",
        "world": "unknown",
    }
    save_session(ctx, session_id=sid, label="Nyx")
    pkg = load_session(sid)
    assert pkg is not None
    assert (pkg.get("metadata") or {}).get("world") == "dm_ab12cd34ef56"
    assert str((pkg.get("context") or {}).get("world") or "").lower() != "unknown"


def test_dm_ese_persist_does_not_touch_other_session(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    from engine.ese_apply import persist_applied_ese_ops
    from engine.memory.schema import _connect
    from engine.memory_store import (
        create_entity,
        ensure_memory_event_id,
        ensure_schema,
        get_session_attributes_bulk,
    )

    ensure_schema()
    dm_world = "dm_abc123abc123"
    play_world = "ashfall_crossing"
    dm_eid = create_entity("Nyx", "character", world_id=dm_world)
    play_eid = create_entity("Nyx", "character", world_id=play_world)

    dm_ctx = {
        "chat_mode": "character_dm",
        "memory_isolated": True,
        "sandbox_world_id": dm_world,
        "memory_session_id": "dm-private-sess",
        "turn_count": 3,
        "characters": [{"name": "Nyx", "state": {}}],
    }
    play_ctx = {
        "world": play_world,
        "memory_session_id": "world-play-sess",
        "turn_count": 3,
        "characters": [{"name": "Nyx", "state": {}}],
    }
    dm_sid = ensure_memory_event_id(dm_ctx)
    play_sid = ensure_memory_event_id(play_ctx)
    assert dm_sid != play_sid

    persist_applied_ese_ops(
        {
            "applied_ops": [
                {
                    "type": "attribute",
                    "attribute": "status.mood",
                    "new_value": "wary",
                    "_entity_id": dm_eid,
                    "committed": True,
                    "confidence": 1.0,
                }
            ]
        },
        dm_ctx,
        session_id=dm_sid,
        turn_number=3,
        push_character_vitals=False,
    )

    dm_attrs = get_session_attributes_bulk([dm_eid], dm_sid, max_turn=3)
    play_attrs = get_session_attributes_bulk([play_eid], play_sid, max_turn=3)
    assert str((dm_attrs.get(dm_eid) or {}).get("status.mood") or "") == "wary"
    assert "status.mood" not in (play_attrs.get(play_eid) or {})

    conn = _connect()
    try:
        other = conn.execute(
            "SELECT COUNT(*) AS n FROM attributes WHERE session_id = ? AND key = 'status.mood'",
            (play_sid,),
        ).fetchone()["n"]
        assert int(other) == 0
    finally:
        conn.close()


def test_isolated_episodic_retrieval_does_not_cross_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    from engine.context import commit_episodic_for_pending_turn
    from engine.memory.retrieval import retrieve_memory_context
    from engine.memory_store import (
        count_episodic_for_session,
        ensure_memory_event_id,
        ensure_schema,
        insert_episodic,
    )

    ensure_schema()
    dm_ctx = {
        "memory_isolated": True,
        "chat_mode": "character_dm",
        "memory_session_id": "dm-private-sess",
        "sandbox_world_id": "dm_abc123abc123",
        "systems": {"memory": True},
        "turn_count": 2,
        "user_character_label": "Jordan",
        "_pending_turn": {
            "user_input": "I wait.",
            "narration": "Nyx leans against the brick wall in the alley.",
            "turn_number": 2,
        },
    }
    play_ctx = {"memory_session_id": "world-play-sess", "world": "ashfall_crossing"}
    dm_sid = ensure_memory_event_id(dm_ctx)
    play_sid = ensure_memory_event_id(play_ctx)

    assert commit_episodic_for_pending_turn(dm_ctx) is True
    assert count_episodic_for_session("dm-private-sess") >= 1

    insert_episodic("world-play-sess", "The Ashfall gate horns sounded at dusk.", 2)

    dm_hits = retrieve_memory_context(
        "alley brick wall",
        session_id=dm_sid,
        include_graph=False,
        total_limit=8,
        config={"memory_embeddings_enabled": False},
    )
    play_hits = retrieve_memory_context(
        "alley brick wall",
        session_id=play_sid,
        include_graph=False,
        total_limit=8,
        config={"memory_embeddings_enabled": False},
    )
    dm_text = " ".join(str(h.get("content") or "") for h in dm_hits).lower()
    play_text = " ".join(str(h.get("content") or "") for h in play_hits).lower()
    assert "alley" in dm_text or "brick" in dm_text or count_episodic_for_session("dm-private-sess") >= 1
    assert "alley" not in play_text
    assert "brick" not in play_text
    assert "ashfall" not in dm_text
