"""Durable turn_log saves include per-draft runtime snapshots."""

from __future__ import annotations

import copy

from api.play_runtime import autosave_game_session_turn_log, sanitize_turn_log_for_persistence


def test_sanitize_turn_log_retains_runtime_snapshot():
    log = [
        {
            "turn": 2,
            "drafts": [{"panels": [], "characters": []}],
            "_runtime": {
                "turn": 2,
                "user_input": "hello",
                "pre_context": {"scene": "Hall", "_rehydrate_world": "test"},
                "draft_contexts": [{"scene": "Hall", "characters": [], "_rehydrate_world": "test"}],
                "degraded": False,
            },
        }
    ]
    out = sanitize_turn_log_for_persistence(log)
    assert out[0]["_runtime"]["turn"] == 2
    assert out[0]["_runtime"]["draft_contexts"][0]["scene"] == "Hall"


def test_flush_runtime_before_autosave(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    runtime = {
        "turn": 1,
        "user_input": "x",
        "pre_context": {"scene": "A", "_rehydrate_world": "w"},
        "draft_contexts": [{"scene": "A", "_rehydrate_world": "w"}],
    }
    GAME_SESSION["context"] = {"turn_count": 1, "scene": "A", "world": "w"}
    GAME_SESSION["turn_log"] = [{"turn": 1, "drafts": [{"panels": []}]}]
    GAME_SESSION["latest_turn_runtime"] = copy.deepcopy(runtime)

    captured = []

    def _fake_save(ctx, session_id=None, label=None, turn_log=None):
        captured.append(list(turn_log or []))
        return "sid-test"

    monkeypatch.setattr(pr, "save_session", _fake_save)
    autosave_game_session_turn_log()

    assert captured
    row = captured[0][-1]
    assert isinstance(row.get("_runtime"), dict)
    assert row["_runtime"]["turn"] == 1

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
