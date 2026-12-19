"""Ordinary load restores director lists. Migrate keeps an existing memory id."""

import sqlite3

import pytest

from engine.memory_store import create_entity, ensure_schema, normalize_memory_event_id


MEMORY_ID = "6f1e8c2a-9b34-4d5e-8a11-0c2d3e4f5a6b"
FILE_ID = "ashfall_gate_save"


def _plant_attribute(db_path, *, entity_id, session_id, turn, key, value):
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT INTO attributes (
                entity_id, key, value, value_type, confidence, source,
                session_id, turn_number, created_at
            ) VALUES (?, ?, ?, 'str', 1.0, 'analyst', ?, ?, 1)
            """,
            (int(entity_id), key, value, int(session_id), int(turn)),
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def saved_world(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "sessions.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)
    world = tmp_path / "worlds" / "bleedworld"
    world.mkdir(parents=True)
    (world / "config.json").write_text("{}", encoding="utf-8")
    (world / "world.json").write_text("{}", encoding="utf-8")
    ensure_schema()
    return tmp_path


def _save(session_id, context, *, memory_mode=""):
    from engine.session_store import persist_session

    meta = {
        "session_id": session_id,
        "label": session_id,
        "world": "bleedworld",
        "turn_count": int(context.get("turn_count") or 0),
    }
    if memory_mode:
        meta["memory_mode"] = memory_mode
    persist_session({
        "metadata": meta,
        "context": context,
        "turn_log": [],
    })


def _load(session_id):
    from api.routers.session_load import LoadRequest, _load_game_unlocked
    from api.state import GAME_SESSION

    _load_game_unlocked(LoadRequest(session_id=session_id))
    return GAME_SESSION.get("context") or {}


def test_ordinary_load_restores_locations_and_commitments(saved_world):
    from api.state import GAME_SESSION
    from engine.state_manager import close_state_manager

    locations = [{"name": "The Diner"}]
    commitments = [{"who": "Ren", "what": "meet at dusk", "status": "open"}]
    itinerary = [{"id": "diner", "label": "Diner", "status": "pending"}]
    _save("with-director", {
        "world": "bleedworld",
        "scene": "Gate",
        "user_character": "",
        "characters": [],
        "turn_count": 1,
        "session_itinerary": itinerary,
        "session_locations": locations,
        "session_commitments": commitments,
    })
    _save("empty-director", {
        "world": "bleedworld",
        "scene": "Gate",
        "user_character": "",
        "characters": [],
        "turn_count": 0,
        "session_locations": [],
        "session_commitments": [],
    })
    _save("plain", {
        "world": "bleedworld",
        "scene": "Gate",
        "user_character": "",
        "characters": [],
        "turn_count": 0,
    })
    try:
        loaded = _load("with-director")
        assert loaded["session_locations"] == locations
        assert loaded["session_commitments"] == commitments
        assert loaded["session_itinerary"] == itinerary

        empty = _load("empty-director")
        assert empty["session_locations"] == []
        assert empty["session_commitments"] == []
        assert "session_itinerary" not in empty

        plain = _load("plain")
        assert "session_locations" not in plain
        assert "session_commitments" not in plain
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_load_keeps_a_saved_memory_event_id_that_is_not_the_file_hash(saved_world):
    """Init can rename the string id after the integer id is already bound."""
    from api.state import GAME_SESSION
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory.replay import write_checkpoint
    from engine.state_manager import close_state_manager

    memory_id = "kept-playthrough-id"
    event_id = normalize_memory_event_id(memory_id)
    file_id = "file-save-id"
    assert event_id != normalize_memory_event_id(file_id)
    checkpoint_ctx = {
        "memory_session_id": memory_id,
        "memory_event_id": event_id,
        "memory_mode": "event_sourced",
        "world": "bleedworld",
        "scene": "Ember Market",
        "turn_count": 2,
        "user_character": "jordan_reed",
        "characters": [{
            "name": "Jordan Reed",
            "character_id": "jordan_reed",
            "is_player": True,
            "state": {
                "stats": {"hp": 95, "max_hp": 100, "energy": 100, "max_energy": 100},
                "inventory": [{"id": "ember-salt_vial", "name": "ember-salt vial", "qty": 1}],
            },
        }],
        "_session_secrets": [{
            "id": "sess_cipher",
            "body": "cinder-nine-ash",
            "audiences": ["Mira Ashford"],
        }],
    }
    enable_event_sourced_mode(checkpoint_ctx)
    write_checkpoint(checkpoint_ctx, turn_number=2)
    _save(
        file_id,
        {
            "world": "bleedworld",
            "scene": "Ember Market",
            "user_character": "jordan_reed",
            "characters": [{
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "state": {"stats": {"hp": 100, "max_hp": 100}},
            }],
            "turn_count": 2,
            "memory_session_id": file_id,
            "memory_event_id": event_id,
            "memory_mode": "event_sourced",
            "_session_secrets": [{
                "id": "sess_cipher",
                "body": "cinder-nine-ash",
                "audiences": ["Mira Ashford"],
            }],
        },
        memory_mode="event_sourced",
    )
    try:
        loaded = _load(file_id)
        assert loaded["memory_event_id"] == event_id
        jordan = next(row for row in loaded["characters"] if row.get("name") == "Jordan Reed")
        assert jordan["state"]["stats"]["hp"] == 95
        names = [
            (item.get("name") or item.get("id")) if isinstance(item, dict) else item
            for item in (jordan.get("state") or {}).get("inventory") or []
        ]
        assert any("ember-salt" in str(name) for name in names)
        secrets = loaded.get("_session_secrets") or []
        assert len(secrets) == 1
        assert secrets[0].get("id") == "sess_cipher"
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_load_keeps_the_occupancy_site_stamp(saved_world):
    """An older checkpoint omitted the site stamp. Load still keeps the entered site."""
    from api.state import GAME_SESSION
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory.replay import write_checkpoint
    from engine.state_manager import close_state_manager

    memory_id = "occupancy-playthrough-id"
    event_id = normalize_memory_event_id(memory_id)
    file_id = "occupancy-save-id"
    checkpoint_ctx = {
        "memory_session_id": memory_id,
        "memory_event_id": event_id,
        "memory_mode": "event_sourced",
        "world": "bleedworld",
        "scene": "Ember Market",
        "turn_count": 2,
        "user_character": "jordan_reed",
        "characters": [{
            "name": "Jordan Reed",
            "character_id": "jordan_reed",
            "is_player": True,
            "state": {"stats": {"hp": 95, "max_hp": 100}},
        }],
    }
    enable_event_sourced_mode(checkpoint_ctx)
    write_checkpoint(checkpoint_ctx, turn_number=2)
    _save(
        file_id,
        {
            "world": "bleedworld",
            "scene": "Ember Market",
            "user_character": "jordan_reed",
            "characters": checkpoint_ctx["characters"],
            "turn_count": 2,
            "memory_session_id": memory_id,
            "memory_event_id": event_id,
            "memory_mode": "event_sourced",
            "_encounter_last_location": "embermarket",
            "_encounter_state": {"location": "Ember Market", "site": "embermarket", "turn": 2},
        },
        memory_mode="event_sourced",
    )
    try:
        loaded = _load(file_id)
        assert loaded.get("_encounter_last_location") == "embermarket"
        assert (loaded.get("_encounter_state") or {}).get("site") == "embermarket"
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_event_sourced_load_keeps_memory_id_and_checkpoint_director_state(saved_world):
    from api.state import GAME_SESSION
    from engine.memory.attributes import get_active_attributes
    from engine.memory.identity import coerce_scoped_session_id
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory.replay import write_checkpoint
    from engine.memory.transfer import dump_session_memory_graph
    from engine.state_manager import close_state_manager

    assert normalize_memory_event_id(MEMORY_ID) != normalize_memory_event_id(FILE_ID)
    checkpoint_ctx = {
        "memory_session_id": MEMORY_ID,
        "memory_mode": "event_sourced",
        "world": "bleedworld",
        "scene": "Gate",
        "characters": [],
        "turn_count": 2,
        "session_locations": [{"name": "Checkpoint Site"}],
        "session_commitments": [{"who": "Ren", "what": "from the checkpoint", "status": "open"}],
        "session_itinerary": [{"id": "dock", "label": "Dock", "status": "pending"}],
        "music_mood": "social",
        "session_staged_npcs": ["Ren"],
    }
    enable_event_sourced_mode(checkpoint_ctx)
    write_checkpoint(checkpoint_ctx, turn_number=2)
    bound = int(checkpoint_ctx["memory_event_id"])
    assert bound == normalize_memory_event_id(MEMORY_ID)
    eid = create_entity("Ren", "character", world_id="bleedworld")
    _plant_attribute(
        saved_world / "engine.db",
        entity_id=eid,
        session_id=bound,
        turn=2,
        key="mood.kept",
        value="steady",
    )
    _save(
        FILE_ID,
        {
            "world": "bleedworld",
            "scene": "Gate",
            "user_character": "",
            "characters": [],
            "turn_count": 2,
            "memory_session_id": MEMORY_ID,
            "memory_mode": "event_sourced",
            "session_locations": [{"name": "Document Site"}],
            "session_commitments": [{"who": "Ren", "what": "from the document", "status": "open"}],
        },
        memory_mode="event_sourced",
    )
    try:
        loaded = _load(FILE_ID)
        assert loaded["memory_session_id"] == MEMORY_ID
        assert loaded["memory_event_id"] == bound
        assert loaded["session_locations"] == [{"name": "Checkpoint Site"}]
        assert loaded["session_commitments"] == [
            {"who": "Ren", "what": "from the checkpoint", "status": "open"}
        ]
        assert loaded["music_mood"] == "social"
        assert loaded["session_staged_npcs"] == ["Ren"]
        assert coerce_scoped_session_id(loaded["memory_session_id"]) == bound
        assert get_active_attributes(eid, session_id=bound)["mood.kept"] == "steady"
        exported = dump_session_memory_graph(loaded)
        assert any(row.get("key") == "mood.kept" for row in exported["attributes"])
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def _migrate(context, *, session_id):
    from api.routers.session import MigrateEventSourcedBody, migrate_to_event_sourced
    from api.state import GAME_SESSION

    GAME_SESSION.clear()
    GAME_SESSION["session_id"] = session_id
    GAME_SESSION["context"] = context
    GAME_SESSION["turn_log"] = []
    body = MigrateEventSourcedBody(session_id=session_id or None)
    return migrate_to_event_sourced(body), GAME_SESSION["context"]


def test_migrate_keeps_existing_memory_session_id(saved_world):
    from api.state import GAME_SESSION
    from engine.memory.attributes import get_active_attributes
    from engine.memory.identity import coerce_scoped_session_id
    from engine.memory.transfer import dump_session_memory_graph

    assert normalize_memory_event_id(MEMORY_ID) != normalize_memory_event_id(FILE_ID)
    eid = create_entity("Ren", "character", world_id="bleedworld")
    bound = normalize_memory_event_id(MEMORY_ID)
    _plant_attribute(
        saved_world / "engine.db",
        entity_id=eid,
        session_id=bound,
        turn=1,
        key="mood.kept",
        value="steady",
    )
    try:
        _result, ctx = _migrate(
            {
                "memory_session_id": MEMORY_ID,
                "scene": "Gate",
                "characters": [],
                "turn_count": 1,
                "world": "bleedworld",
            },
            session_id=FILE_ID,
        )
        assert ctx["memory_session_id"] == MEMORY_ID
        assert ctx["memory_event_id"] == bound
        assert coerce_scoped_session_id(ctx["memory_session_id"]) == bound
        assert get_active_attributes(eid, session_id=bound)["mood.kept"] == "steady"
        exported = dump_session_memory_graph(dict(ctx))
        assert any(row.get("key") == "mood.kept" for row in exported["attributes"])
    finally:
        GAME_SESSION.clear()


def test_migrate_uses_file_id_only_when_memory_id_is_absent(saved_world):
    from api.state import GAME_SESSION

    try:
        _result, ctx = _migrate(
            {
                "scene": "Gate",
                "characters": [],
                "turn_count": 0,
                "world": "bleedworld",
            },
            session_id=FILE_ID,
        )
        assert ctx["memory_session_id"] == FILE_ID
        assert ctx["memory_event_id"] == normalize_memory_event_id(FILE_ID)
    finally:
        GAME_SESSION.clear()


def test_migrate_mints_a_memory_id_when_neither_id_is_set(saved_world):
    from api.state import GAME_SESSION

    try:
        result, ctx = _migrate(
            {
                "scene": "Gate",
                "characters": [],
                "turn_count": 0,
                "world": "bleedworld",
            },
            session_id="",
        )
        minted = str(ctx.get("memory_session_id") or "").strip()
        assert minted
        assert minted != str(result.get("session_id") or "")
        assert ctx["memory_event_id"] == normalize_memory_event_id(minted)
    finally:
        GAME_SESSION.clear()
