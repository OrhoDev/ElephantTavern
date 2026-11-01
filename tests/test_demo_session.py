"""Seeded Ashfall demo chats: once, skip-on-delete, no GAME_SESSION mutation."""

from pathlib import Path

import pytest

from engine.demo_session import (
    DEMO_SESSION_ID,
    note_demo_deleted,
    seed_demo_session_if_needed,
    seed_demo_talk_session_if_needed,
    session_is_demo,
)
from engine.session_store import delete_session, load_session, persist_session


@pytest.fixture()
def isolated_saves(tmp_path, monkeypatch):
    sess_db = tmp_path / "engine.db"
    mem_db = tmp_path / "mem.db"
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", mem_db)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()
    return tmp_path


def test_session_is_demo_id_and_flag():
    assert session_is_demo({"session_id": DEMO_SESSION_ID})
    assert not session_is_demo({"session_id": "demo_talk_ren"})
    assert session_is_demo({"demo": True}, "other")
    assert not session_is_demo({"session_id": "ashfall_crossing_foo"}, "ashfall_crossing_foo")


def test_seed_demo_creates_once_without_touching_game_session(isolated_saves):
    from pathlib import Path

    world = Path("worlds") / "ashfall_crossing" / "config.json"
    if not world.is_file():
        pytest.skip("ashfall_crossing not in workspace")

    from api.state import GAME_SESSION

    before = dict(GAME_SESSION)
    assert seed_demo_session_if_needed() is True
    pkg = load_session(DEMO_SESSION_ID)
    assert pkg is not None
    meta = pkg.get("metadata") or {}
    ctx = pkg.get("context") or {}
    assert meta.get("session_id") == DEMO_SESSION_ID
    assert meta.get("demo") is True
    assert meta.get("world") == "ashfall_crossing"
    assert meta.get("label") == "Crossing Gate"
    assert str(ctx.get("user_character") or "").lower() == "jordan_reed"
    assert int(ctx.get("turn_count") or 0) == 1
    log = pkg.get("turn_log") or []
    assert len(log) >= 2
    assert any((e or {}).get("bootstrap") for e in log if isinstance(e, dict))
    assert GAME_SESSION.get("session_id") == before.get("session_id")
    assert GAME_SESSION.get("context") is before.get("context")

    assert seed_demo_session_if_needed() is False
    assert load_session(DEMO_SESSION_ID) is not None


def test_deleted_demo_is_not_reseeded(isolated_saves):
    from pathlib import Path

    world = Path("worlds") / "ashfall_crossing" / "config.json"
    if not world.is_file():
        pytest.skip("ashfall_crossing not in workspace")

    assert seed_demo_session_if_needed() is True
    assert delete_session(DEMO_SESSION_ID) is True
    assert load_session(DEMO_SESSION_ID) is None
    assert seed_demo_session_if_needed() is False
    assert load_session(DEMO_SESSION_ID) is None


def test_note_demo_deleted_ignores_other_ids(isolated_saves):
    note_demo_deleted("some_other_session")
    from pathlib import Path

    world = Path("worlds") / "ashfall_crossing" / "config.json"
    if not world.is_file():
        pytest.skip("ashfall_crossing not in workspace")
    assert seed_demo_session_if_needed() is True


def test_seed_demo_closes_state_manager(isolated_saves, monkeypatch):
    from pathlib import Path

    from engine import state_manager as sm_mod
    from engine.state_manager import StateManager as RealSM

    world = Path("worlds") / "ashfall_crossing" / "config.json"
    if not world.is_file():
        pytest.skip("ashfall_crossing not in workspace")

    closed = []

    class TrackingSM(RealSM):
        def close(self):
            closed.append(True)
            return super().close()

    monkeypatch.setattr(sm_mod, "StateManager", TrackingSM)
    assert seed_demo_session_if_needed() is True
    assert closed


def test_talk_demo_is_not_seeded(isolated_saves):
    assert seed_demo_talk_session_if_needed() is False
    assert load_session("demo_talk_ren") is None


def test_delete_unknown_world_does_not_treat_as_ashfall(isolated_saves, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "engine.dm_sandbox.delete_dm_sandbox",
        lambda wid: calls.append(wid) or True,
    )
    persist_session(
        {
            "metadata": {
                "session_id": "orphan_unknown",
                "world": "unknown",
                "label": "orphan",
                "chat_mode": "character_dm",
            },
            "context": {"world": "unknown", "chat_mode": "character_dm"},
            "turn_log": [],
        }
    )
    assert delete_session("orphan_unknown") is True
    assert calls == []


