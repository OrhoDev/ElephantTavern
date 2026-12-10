"""Rewind without a per-turn slot must not move the live session or delete rows."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException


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
