"""coerce_latest_runtime must not clone live RAM into every draft slot."""

from __future__ import annotations

import copy

import pytest

from engine.memory.policy import enable_event_sourced_mode
from engine.memory_store import create_entity, ensure_memory_event_id


def _live_ctx(turn: int = 3):
    return {
        "turn_count": turn,
        "memory_session_id": "coerce-test",
        "memory_mode": "event_sourced",
        "world": "test",
        "world_id": "test",
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver", "state": {"stats": {}}}],
        "scene": "Practice room",
        "combat_active": False,
        "chrono": {},
        "global_inventory": [],
        "world_state": "",
        "nce_muted_entries": {},
        "event_log": [],
        "user_character": "Jordan Reed",
    }


def test_coerce_fallback_keeps_per_draft_characters(isolated_mem, monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()

    live = _live_ctx(3)
    enable_event_sourced_mode(live)
    ensure_memory_event_id(live)
    create_entity("Ren Carver", "character", world_id="test")
    create_entity("Guild Officer Kesh", "character", world_id="test")

    wallace_chars = [
        {"name": "Ren Carver", "character_id": "ren_carver", "state": {"stats": {}}},
        {"name": "Guild Officer Kesh", "character_id": "wallace", "state": {"stats": {}}},
    ]
    kim_only = [copy.deepcopy(wallace_chars[0])]

    GAME_SESSION["context"] = copy.deepcopy(live)
    GAME_SESSION["context"]["characters"] = kim_only
    GAME_SESSION["session_id"] = "save-coerce"
    GAME_SESSION["latest_turn_runtime"] = None
    GAME_SESSION["turn_log"] = [
        {
            "turn": 3,
            "active_draft_index": 1,
            "drafts": [
                {
                    "panels": [],
                    "characters": wallace_chars,
                    "scene": "Kitchen",
                },
                {
                    "panels": [],
                    "characters": kim_only,
                    "scene": "Practice room",
                },
            ],
        }
    ]

    runtime = pr.coerce_latest_runtime(GAME_SESSION["turn_log"][-1])
    assert runtime is not None
    assert runtime.get("degraded") is True
    dcs = runtime.get("draft_contexts") or []
    assert len(dcs) == 2
    names0 = {str(c.get("name") or "") for c in (dcs[0].get("characters") or [])}
    names1 = {str(c.get("name") or "") for c in (dcs[1].get("characters") or [])}
    assert "Guild Officer Kesh" in names0
    assert "Guild Officer Kesh" not in names1
    assert str(dcs[0].get("scene") or "") == "Kitchen"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


@pytest.fixture()
def isolated_mem(tmp_path, monkeypatch):
    db_path = tmp_path / "engine.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()
    return db_path
