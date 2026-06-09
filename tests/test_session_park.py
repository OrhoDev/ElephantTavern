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
