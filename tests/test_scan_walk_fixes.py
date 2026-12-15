"""Walk/scan regressions: seed, load lineage, hydrate, persist_failures."""

from __future__ import annotations

import pytest


def test_load_missing_memory_session_id_uses_save_id(tmp_path, monkeypatch):
    from api.routers.session_load import LoadRequest, _load_game_unlocked
    from api.state import GAME_SESSION
    from engine.session_store import persist_session
    from engine.state_manager import close_state_manager

    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "sessions.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)

    world = tmp_path / "worlds" / "lineageworld"
    world.mkdir(parents=True)
    (world / "config.json").write_text("{}", encoding="utf-8")
    (world / "world.json").write_text("{}", encoding="utf-8")

    persist_session({
        "metadata": {
            "session_id": "sess_lineage",
            "label": "Lineage",
            "world": "lineageworld",
            "turn_count": 0,
        },
        "context": {
            "world": "lineageworld",
            "scene": "Gate",
            "user_character": "",
            "characters": [],
            "turn_count": 0,
        },
        "turn_log": [],
    })

    try:
        _load_game_unlocked(LoadRequest(session_id="sess_lineage"))
        ctx = GAME_SESSION.get("context") or {}
        assert ctx.get("memory_session_id") == "sess_lineage"
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_ese_hydrate_failure_does_not_report_loaded(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from api.routers.session_load import LoadRequest, _load_game_unlocked
    from api.state import GAME_SESSION
    from engine.session_store import persist_session
    from engine.state_manager import close_state_manager

    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "sessions.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)

    def _boom(*_a, **_k):
        raise RuntimeError("replay down")

    monkeypatch.setattr(
        "engine.memory.replay.hydrate_event_sourced_session",
        _boom,
    )

    world = tmp_path / "worlds" / "eseworld"
    world.mkdir(parents=True)
    (world / "config.json").write_text("{}", encoding="utf-8")
    (world / "world.json").write_text("{}", encoding="utf-8")

    persist_session({
        "metadata": {
            "session_id": "sess_ese",
            "label": "ESE",
            "world": "eseworld",
            "turn_count": 1,
            "memory_mode": "event_sourced",
        },
        "context": {
            "world": "eseworld",
            "scene": "Gate",
            "user_character": "",
            "characters": [],
            "turn_count": 1,
            "memory_session_id": "sess_ese",
            "memory_mode": "event_sourced",
        },
        "turn_log": [],
    })

    try:
        with pytest.raises(HTTPException) as ei:
            _load_game_unlocked(LoadRequest(session_id="sess_ese"))
        assert ei.value.status_code == 500
        assert "memory" in str(ei.value.detail).lower()
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_persist_turn_records_vitals_persist_errors(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = {
        "memory_session_id": "sess-pf",
        "turn_count": 1,
        "scene": "Gate",
        "characters": [],
        "world_state": "",
    }
    GAME_SESSION["turn_log"] = []
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "sid")
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda *_a, **_k: False)
    monkeypatch.setattr(pr, "launch_deferred_analyst", lambda **_k: None)
    try:
        payload = pr.persist_turn_from_data(
            "look",
            {
                "scene": "Gate",
                "panels": [{"type": "narration", "text": "Ash drifts."}],
                "narration_text": "Ash drifts.",
                "characters": [],
                "diagnostics": {
                    "vitals_persist_errors": [
                        {"stage": "vitals_push", "error": "RuntimeError: mirror down"}
                    ]
                },
            },
            {},
        )
        fails = (payload.get("diagnostics") or {}).get("persist_failures") or []
        assert fails
        assert any("mirror down" in str(f.get("error") or "") for f in fails)
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
