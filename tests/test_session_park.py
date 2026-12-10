"""Session park API saves before clearing in-memory game state."""

import pytest
from fastapi.testclient import TestClient

import api as api_mod
import engine.session_store as session_store


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Isolate session DB so tests never pollute dev saves/engine.db."""
    db = tmp_path / "test_engine.db"
    monkeypatch.setattr(session_store, "DB_PATH", db)
    monkeypatch.setattr(session_store, "_schema_ready", False)
    api_mod.GAME_SESSION.clear()
    return TestClient(api_mod.app)


def test_park_without_session(client):
    r = client.post("/api/park")
    assert r.status_code == 200
    assert r.json()["status"] == "no_session"


def test_play_prefs_save_failure_puts_the_cast_back(client, monkeypatch, tmp_path):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory.attributes import snapshot_location_current
    from engine.memory.schema import ensure_schema
    from engine.memory_store import create_entity, set_attribute

    ensure_schema()
    eid = create_entity("Mira", "character", world_id="ashfall")
    set_attribute(
        eid, "location.current", "Kitchen", "text",
        source="system", session_id=7, turn_number=1,
    )
    api_mod.GAME_SESSION["context"] = {
        "scene": "Kitchen",
        "world": "ashfall",
        "memory_session_id": 7,
        "turn_count": 1,
        "characters": [{"name": "Mira", "location": {"current": "Kitchen"}}],
        "session_prefs": {},
        "chrono": {"day": 1, "minutes": 0},
    }
    api_mod.GAME_SESSION["turn_log"] = [{"turn": 1, "scene": "Kitchen"}]

    def _move(context, label, source="", diagnostics=None):
        context["scene"] = label
        context["characters"] = [
            {"name": "Mira", "location": {"current": label}},
            {"name": "Cook", "location": {"current": label}},
        ]
        set_attribute(
            eid, "location.current", label, "text",
            source="system", session_id=7, turn_number=1,
        )
        return {"label": label, "previous": "Kitchen"}

    monkeypatch.setattr("engine.presence.boundary.commit_scene_with_side_effects", _move)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("disk")

    monkeypatch.setattr("api.routers.session.save_session", _boom)
    response = client.post("/api/session/play_prefs", json={"scene": "Hall"})
    assert response.status_code == 500
    ctx = api_mod.GAME_SESSION["context"]
    assert ctx["scene"] == "Kitchen"
    assert [row["name"] for row in ctx["characters"]] == ["Mira"]
    assert snapshot_location_current(7)[eid] == "Kitchen"


def test_story_choices_save_failure_keeps_the_previous_lines(client, monkeypatch):
    api_mod.GAME_SESSION["context"] = {
        "systems": {"story_choices": True},
        "characters": [],
        "scene": "Hall",
    }
    api_mod.GAME_SESSION["turn_log"] = [{
        "turn": 1,
        "story_choices": ["Old."],
        "diagnostics": {},
    }]

    async def _lines(_snapshot, avoid=None):
        return ["New."]

    monkeypatch.setattr("engine.player_suggest.generate_story_choices", _lines)
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: None)
    response = client.post("/api/turn/choices", json={})
    assert response.status_code == 500
    assert api_mod.GAME_SESSION["turn_log"][0]["story_choices"] == ["Old."]


def test_park_keeps_the_live_session_when_save_fails(client, monkeypatch):
    api_mod.GAME_SESSION["context"] = {
        "scene": "Test scene",
        "turn_count": 2,
        "user_character": "hero",
        "characters": [],
        "history": [],
    }
    api_mod.GAME_SESSION["turn_log"] = [
        {"turn": 1, "user_input": "hi", "panels": [], "scene": "Test scene"},
    ]
    monkeypatch.setattr("api.routers.session._autosave_game_session_turn_log", lambda: None)

    r = client.post("/api/park")
    assert r.status_code == 500
    assert api_mod.GAME_SESSION["context"]["scene"] == "Test scene"
    assert api_mod.GAME_SESSION["turn_log"]


def test_park_persists_then_clears(client):
    api_mod.GAME_SESSION["context"] = {
        "scene": "Test scene",
        "turn_count": 2,
        "user_character": "hero",
        "characters": [],
        "history": [],
        "_rehydrate_world": "standalone",
        "standalone": True,
    }
    api_mod.GAME_SESSION["turn_log"] = [
        {"turn": 1, "user_input": "hi", "panels": [], "scene": "Test scene"},
    ]
    api_mod.GAME_SESSION["session_label"] = "Park test"

    r = client.post("/api/park")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "parked"
    assert body["session_id"]
    assert api_mod.GAME_SESSION == {}

    listed = client.get("/api/sessions").json().get("sessions") or []
    ids = [s.get("session_id") for s in listed]
    assert body["session_id"] in ids
