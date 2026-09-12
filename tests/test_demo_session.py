"""Seeded Ashfall demo chats: once, skip-on-delete, no GAME_SESSION mutation."""

import shutil
from pathlib import Path

import pytest

from engine.demo_session import (
    DEMO_SESSION_ID,
    DEMO_TALK_SESSION_ID,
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


@pytest.fixture()
def isolated_talk_worlds(isolated_saves, tmp_path, monkeypatch):
    src_world = Path("worlds") / "ashfall_crossing"
    if not (src_world / "config.json").is_file():
        pytest.skip("ashfall_crossing not in workspace")
    src_lib = Path("library") / "characters"
    if not (src_lib / "ren_carver.json").is_file() or not (src_lib / "jordan_reed.json").is_file():
        pytest.skip("Ren or Jordan library card missing")

    worlds = tmp_path / "worlds"
    shutil.copytree(src_world, worlds / "ashfall_crossing")
    shutil.copytree(src_lib, tmp_path / "library" / "characters")

    monkeypatch.setattr("engine.authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.character_storage.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.dm_sandbox.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.studio.library_manager.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.catalog_resolve.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)
    return tmp_path


def test_session_is_demo_id_and_flag():
    assert session_is_demo({"session_id": DEMO_SESSION_ID})
    assert session_is_demo({"session_id": DEMO_TALK_SESSION_ID})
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


def test_seed_talk_demo_creates_once_without_touching_game_session(isolated_talk_worlds):
    from api.state import GAME_SESSION
    from engine.dm_sandbox import is_dm_sandbox_world, sandbox_path

    before = dict(GAME_SESSION)
    assert seed_demo_talk_session_if_needed() is True
    pkg = load_session(DEMO_TALK_SESSION_ID)
    assert pkg is not None
    meta = pkg.get("metadata") or {}
    ctx = pkg.get("context") or {}
    assert meta.get("session_id") == DEMO_TALK_SESSION_ID
    assert meta.get("demo") is True
    assert meta.get("label") == "Ren's stall"
    assert str(meta.get("chat_mode") or ctx.get("chat_mode") or "") == "character_dm"
    assert ctx.get("memory_isolated") is True
    world = str(meta.get("world") or "")
    sandbox = str(meta.get("sandbox_world_id") or ctx.get("sandbox_world_id") or "")
    assert is_dm_sandbox_world(world)
    assert is_dm_sandbox_world(sandbox)
    assert world != "unknown"
    assert sandbox != "unknown"
    assert sandbox_path(sandbox).is_dir()
    assert str(ctx.get("user_character") or "").lower() == "jordan_reed"
    log = pkg.get("turn_log") or []
    assert len(log) >= 2
    assert GAME_SESSION.get("session_id") == before.get("session_id")
    assert GAME_SESSION.get("context") is before.get("context")

    assert seed_demo_talk_session_if_needed() is False
    assert load_session(DEMO_TALK_SESSION_ID) is not None


def test_deleted_talk_demo_is_not_reseeded_and_removes_sandbox(isolated_talk_worlds):
    from engine.dm_sandbox import sandbox_path

    assert seed_demo_talk_session_if_needed() is True
    pkg = load_session(DEMO_TALK_SESSION_ID)
    sandbox = str((pkg.get("metadata") or {}).get("sandbox_world_id") or "")
    assert sandbox
    assert sandbox_path(sandbox).is_dir()
    assert delete_session(DEMO_TALK_SESSION_ID) is True
    assert load_session(DEMO_TALK_SESSION_ID) is None
    assert not sandbox_path(sandbox).exists()
    assert seed_demo_talk_session_if_needed() is False
    assert load_session(DEMO_TALK_SESSION_ID) is None


def test_talk_and_gate_demo_skips_are_independent(isolated_talk_worlds):
    assert seed_demo_talk_session_if_needed() is True
    assert delete_session(DEMO_TALK_SESSION_ID) is True
    assert seed_demo_talk_session_if_needed() is False
    assert seed_demo_session_if_needed() is True
    assert load_session(DEMO_SESSION_ID) is not None
    assert load_session(DEMO_TALK_SESSION_ID) is None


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


def test_delete_character_dm_calls_delete_sandbox_when_id_set(isolated_talk_worlds, monkeypatch):
    from engine.dm_sandbox import sandbox_path

    assert seed_demo_talk_session_if_needed() is True
    pkg = load_session(DEMO_TALK_SESSION_ID)
    sandbox = str((pkg.get("metadata") or {}).get("sandbox_world_id") or "")
    assert sandbox
    calls = []
    real_delete = __import__("engine.dm_sandbox", fromlist=["delete_dm_sandbox"]).delete_dm_sandbox

    def _tracked(wid):
        calls.append(wid)
        return real_delete(wid)

    monkeypatch.setattr("engine.dm_sandbox.delete_dm_sandbox", _tracked)
    assert delete_session(DEMO_TALK_SESSION_ID) is True
    assert sandbox in calls
    assert not sandbox_path(sandbox).exists()

