"""Timeline rewind / branch helpers and rewind-to-active restore and failure atomicity."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from engine.memory.schema import _connect
from engine.memory_store import ensure_schema, log_event
from engine.timeline_ops import (
    landing_turn,
    truncate_turn_log,
    validate_rewind_target,
    rebuild_history_from_turn_log,
)


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _panels_to_text(panels):
    if not panels:
        return ""
    return str(panels[0].get("text") or "")


def test_truncate_turn_log():
    log = [{"turn": 1}, {"turn": 2}, {"turn": 3}]
    out = truncate_turn_log(log, 2)
    assert len(out) == 2
    assert out[-1]["turn"] == 2


def test_validate_rewind_target():
    log = [{"turn": 1}, {"turn": 2}]
    ok, _ = validate_rewind_target(log, 2)
    assert ok
    ok2, err = validate_rewind_target(log, 5)
    assert not ok2
    assert "does not exist" in err
    ok0, _ = validate_rewind_target(log, 0)
    assert ok0
    ok_empty, err_empty = validate_rewind_target([], 0)
    assert not ok_empty
    assert err_empty


@pytest.mark.parametrize("turns, asked, lands", [
    ([0, 2, 3], 1, 0), ([0, 1, 2, 4], 3, 2), ([1, 2, 3], 2, 2), ([2, 3], 1, 0), ([0, 1], 0, 0),
])
def test_a_rewind_never_lands_later_than_asked(turns, asked, lands):
    log = [{"turn": n} for n in turns]
    assert validate_rewind_target(log, asked)[0]
    assert landing_turn(log, asked) == lands


def test_rebuild_history():
    log = [
        {"turn": 1, "user_input": "hi", "panels": [{"type": "narration", "text": "Hello"}]},
    ]
    hist = rebuild_history_from_turn_log(log, panels_to_text=_panels_to_text)
    assert hist == [
        {"role": "player", "content": "hi"},
        {"role": "narrator", "content": "Hello"},
    ]


def _event_exists(event_id) -> bool:
    conn = _connect()
    try:
        row = conn.execute("SELECT id FROM events WHERE id = ?", (int(event_id),)).fetchone()
        return row is not None
    finally:
        conn.close()


def _rewind_turns(last, *, snapshot_at=None, slot=None):
    turns = []
    for n in range(1, last + 1):
        row = {
            "turn": n,
            "user_input": "go",
            "panels": [{"type": "narration", "text": f"beat {n}"}],
        }
        if snapshot_at is not None and n == snapshot_at and isinstance(slot, dict):
            row["active_draft_index"] = 0
            row["drafts"] = [{
                "diagnostics": {
                    "analyst_pipeline": {
                        "status": "success",
                        "ese_ledger": {"applied_ops": [{"type": "milestone", "content": "kept"}]},
                    }
                }
            }]
            row["_runtime"] = {
                "turn": n,
                "user_input": "go",
                "pre_context": dict(slot),
                "draft_contexts": [slot],
            }
        turns.append(row)
    return turns


def test_event_sourced_rewind_installs_stored_draft_not_replay(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    def _replay(*_a, **_k):
        raise AssertionError("checkpoint replay must not restore this rewind")

    monkeypatch.setattr("engine.memory.replay.apply_event_sourced_rewind", _replay)
    replaced = []

    def _replace(**kwargs):
        replaced.append(kwargs)
        return True

    monkeypatch.setattr("api.routers.session_timeline.replace_turn_analyst_ledger", _replace)
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: None)
    monkeypatch.setattr(
        "api.routers.session_timeline.replace_session_turn_index",
        lambda *_a, **_k: None,
    )

    jordan = {"name": "Jordan Reed", "character_id": "jordan_reed"}
    ren = {"name": "Ren Carver", "character_id": "ren_carver"}
    slot = {
        "scene": "Ember Market",
        "characters": [jordan, ren],
        "chrono": {"phase": "afternoon"},
        "world_state": "Coffee paid.",
        "global_inventory": [],
        "turn_count": 5,
        "memory_mode": "event_sourced",
        "memory_session_id": "rewind-slot",
    }
    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-slot",
        "memory_mode": "event_sourced",
        "turn_count": 8,
        "characters": [jordan],
        "history": [],
        "event_log": [],
        "scene": "Sidewalk",
        "chrono": {"phase": "night"},
        "world_state": "Ren is gone.",
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    turns = []
    for n in range(1, 9):
        row = {
            "turn": n,
            "user_input": "go",
            "panels": [{"type": "narration", "text": f"beat {n}"}],
        }
        if n == 5:
            row["active_draft_index"] = 0
            row["drafts"] = [{
                "diagnostics": {
                    "analyst_pipeline": {
                        "status": "success",
                        "ese_ledger": {"applied_ops": []},
                    }
                }
            }]
            row["_runtime"] = {
                "turn": 5,
                "user_input": "go",
                "pre_context": dict(slot),
                "draft_contexts": [slot],
            }
        turns.append(row)

    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-slot"
    GAME_SESSION["turn_log"] = turns
    try:
        payload = _timeline_apply_to_active(5)
    finally:
        GAME_SESSION.clear()

    names = [c.get("name") for c in payload["characters"]]
    assert "Ren Carver" in names
    assert payload["scene"] == "Ember Market"
    assert payload["scene_display"]
    assert payload["world_state"] == "Coffee paid."
    assert payload["chrono"]["phase"] == "afternoon"
    assert replaced and replaced[0]["turn_no"] == 5
    assert "Jordan Reed" in names


def test_failed_ledger_rewind_keeps_forward_rows(mem, monkeypatch):
    """Ledger replace fails before the forward purge. Those rows stay, and the save is unchanged."""
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-ledger-fail",
        "memory_mode": "event_sourced",
        "turn_count": 20,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Later",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    forward = log_event(sid, 20, "turn", "still in the future")
    slot = dict(ctx)
    slot["turn_count"] = 12
    slot["scene"] = "Earlier"

    monkeypatch.setattr(
        "api.routers.session_timeline.replace_turn_analyst_ledger",
        lambda **_kwargs: False,
    )
    persisted = {"n": 0}
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: persisted.__setitem__("n", persisted["n"] + 1))
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-ledger-fail"
    GAME_SESSION["turn_log"] = _rewind_turns(20, snapshot_at=12, slot=slot)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(12)
        detail = str(exc.value.detail)
        assert exc.value.status_code == 500
        assert _event_exists(forward)
        assert "not changed" in detail
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 20
    finally:
        GAME_SESSION.clear()


def test_failed_event_sourced_replay_keeps_forward_rows(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-replay-fail",
        "memory_mode": "event_sourced",
        "turn_count": 20,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Later",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    forward = log_event(sid, 20, "turn", "still in the future")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("replay broke")

    monkeypatch.setattr("engine.memory.replay.replay_events", _boom)
    persisted = {"n": 0}
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: persisted.__setitem__("n", persisted["n"] + 1))
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-replay-fail"
    GAME_SESSION["turn_log"] = _rewind_turns(20)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(12)
        detail = str(exc.value.detail)
        assert exc.value.status_code == 500
        assert _event_exists(forward)
        assert "not changed" in detail
        assert "trimmed" not in detail.lower()
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 20
    finally:
        GAME_SESSION.clear()


def test_trim_failure_after_replay_does_not_claim_the_save_was_unchanged(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION
    from engine.memory.replay import write_checkpoint
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-trim-fail",
        "memory_mode": "event_sourced",
        "turn_count": 12,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Earlier",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    write_checkpoint(ctx, turn_number=12)
    forward = log_event(sid, 20, "turn", "still in the future")
    ctx["turn_count"] = 20
    ctx["scene"] = "Later"

    def _boom(*_args, **_kwargs):
        raise RuntimeError("archive trim failed")

    monkeypatch.setattr("engine.memory.archive.purge_archive_after_turn", _boom)
    persisted = {"n": 0}
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: persisted.__setitem__("n", persisted["n"] + 1))
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-trim-fail"
    GAME_SESSION["turn_log"] = _rewind_turns(20)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(12)
        detail = str(exc.value.detail)
        assert exc.value.status_code == 500
        assert detail == "Memory could not be trimmed."
        assert "not changed" not in detail
        assert _event_exists(forward)
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 20
    finally:
        GAME_SESSION.clear()
