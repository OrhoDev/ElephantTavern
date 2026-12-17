"""Rewind without a per-turn slot must not move the live session or delete rows."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from engine.agenda_manager import (
    complete_session_agenda,
    get_session_agendas,
    hydrate_session_agendas,
    seed_entity_agendas,
)
from engine.memory.schema import _connect
from engine.memory_store import create_entity, ensure_memory_event_id, ensure_schema, log_event


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def test_event_sourced_rewind_without_a_slot_still_rebuilds(monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    seen = {}

    def _rebuild(merged, *, save_session_id="", target_turn=0):
        seen["sid"] = save_session_id
        seen["turn"] = target_turn
        merged["scene"] = "Rebuilt"
        return merged

    monkeypatch.setattr("engine.memory.replay.apply_event_sourced_rewind", _rebuild)
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: None)
    monkeypatch.setattr(
        "api.routers.session_timeline.replace_session_turn_index",
        lambda *_a, **_k: None,
    )
    ctx = {
        "memory_session_id": "rewind-events",
        "memory_mode": "event_sourced",
        "turn_count": 8,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [{"turn": 8, "text": "later"}],
        "scene": "Later",
        "state_manager": SimpleNamespace(world_name="w", config={}),
    }
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-events"
    GAME_SESSION["turn_log"] = [
        {"turn": n, "user_input": "go", "panels": [{"type": "narration", "text": f"beat {n}"}]}
        for n in range(1, 9)
    ]
    try:
        payload = _timeline_apply_to_active(5)
    finally:
        GAME_SESSION.clear()
    assert seen == {"sid": "rewind-events", "turn": 5}
    assert payload["scene"] == "Rebuilt"
    assert payload["turn_count"] == 5


def test_plain_rewind_without_a_slot_does_not_move_or_delete(monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("nothing was restored, so rows must stay")

    monkeypatch.setattr("engine.memory.replay.purge_session_memory_after_turn", _forbidden)
    monkeypatch.setattr("engine.memory.replay.apply_event_sourced_rewind", _forbidden)
    monkeypatch.setattr("engine.session_store.persist_session", _forbidden)
    ctx = {
        "memory_session_id": "rewind-plain",
        "turn_count": 4,
        "scene": "Now",
        "characters": [{"name": "Hero"}],
        "event_log": [{"turn": 4}],
        "state_manager": SimpleNamespace(world_name="w", config={}),
    }
    log = [{"turn": 1}, {"turn": 2}, {"turn": 3}, {"turn": 4}]
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-plain"
    GAME_SESSION["turn_log"] = log
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(2)
        assert exc.value.status_code == 400
        assert "no saved snapshot" in str(exc.value.detail)
        assert "Refusing to rewind" in str(exc.value.detail)
        assert GAME_SESSION["context"] is ctx
        assert GAME_SESSION["turn_log"] is log
        assert ctx["turn_count"] == 4
        assert ctx["scene"] == "Now"
    finally:
        GAME_SESSION.clear()


def test_snapshot_rewind_without_a_slot_keeps_later_rows(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    eid = create_entity("Hero", "character", world_id="rewind_world")
    seed_entity_agendas(eid, [{"goal": "Win the duel", "agenda_key": "win_duel"}])
    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-save",
        "turn_count": 8,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Dojo",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    hydrate_session_agendas(sid, "rewind_world")
    assert complete_session_agenda(sid, eid, "win_duel", 7, world_id="rewind_world")
    log_event(sid, 4, "turn", "The duel is still going.")
    later = log_event(sid, 8, "turn", "Hero won and left town.")

    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-save"
    GAME_SESSION["turn_log"] = [
        {"turn": n, "user_input": "go", "panels": [{"type": "narration", "text": f"beat {n}"}]}
        for n in range(1, 9)
    ]
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: None)
    monkeypatch.setattr(
        "api.routers.session_timeline.replace_session_turn_index",
        lambda *_a, **_k: None,
    )
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(5)
        assert exc.value.status_code == 400
        assert "no saved snapshot" in str(exc.value.detail)
        assert GAME_SESSION["context"] is ctx
        assert int(GAME_SESSION["context"]["turn_count"]) == 8
        assert len(GAME_SESSION["turn_log"]) == 8
    finally:
        GAME_SESSION.clear()

    conn = _connect()
    try:
        row = conn.execute("SELECT id FROM events WHERE id = ?", (later,)).fetchone()
    finally:
        conn.close()
    assert row is not None
    statuses = {
        str(a.get("agenda_key")): a.get("status")
        for a in get_session_agendas(sid, "rewind_world", include_done=True, prompt_visible_only=False)
    }
    assert statuses.get("win_duel") == "done"
