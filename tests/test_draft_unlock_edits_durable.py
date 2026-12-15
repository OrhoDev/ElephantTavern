"""Unlock / play_prefs / god sim edits must stick on the active draft take."""

from __future__ import annotations

import copy


def _runtime_entry(*, turn: int, scenes: list[str], active: int = 0):
    drafts = [{"scene": s, "diagnostics": {}} for s in scenes]
    draft_contexts = [
        {
            "characters": [{"name": "Hero", "state": {"stats": {"hp": 10 + i, "max_hp": 20}}}],
            "scene": s,
            "chrono": {"enabled": True, "day": 1, "minutes": 420 + (i * 60)},
            "session_prefs": {"hp_color": "#111111"},
        }
        for i, s in enumerate(scenes)
    ]
    return {
        "turn": turn,
        "active_draft_index": active,
        "drafts": drafts,
        "_runtime": {
            "turn": turn,
            "pre_context": {"scene": scenes[0], "session_prefs": {"hp_color": "#111111"}},
            "draft_contexts": draft_contexts,
        },
    }


def test_store_live_on_active_draft_updates_only_that_slot():
    from api.play_runtime import store_live_on_active_draft
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    try:
        entry = _runtime_entry(turn=4, scenes=["Driveway", "Driveway", "Driveway"], active=2)
        live = {
            "characters": [{"name": "Hero", "state": {"stats": {"hp": 7, "max_hp": 20}}}],
            "scene": "Crossing Gate",
            "chrono": {"enabled": True, "day": 2, "minutes": 1080},
            "session_prefs": {"hp_color": "#c44536"},
        }
        GAME_SESSION["context"] = live
        GAME_SESSION["turn_log"] = [entry]
        GAME_SESSION["latest_turn_runtime"] = entry["_runtime"]

        assert store_live_on_active_draft(live, autosave=False) is True

        runtime = GAME_SESSION["turn_log"][-1]["_runtime"]
        dcs = runtime["draft_contexts"]
        assert dcs[0]["scene"] == "Driveway"
        assert dcs[1]["scene"] == "Driveway"
        assert dcs[2]["scene"] == "Crossing Gate"
        assert dcs[2]["chrono"]["day"] == 2
        assert dcs[2]["chrono"]["minutes"] == 1080
        assert GAME_SESSION["turn_log"][-1]["drafts"][2]["scene"] == "Crossing Gate"
        assert GAME_SESSION["turn_log"][-1]["scene"] == "Crossing Gate"
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_slash_command_mode_flushes_scene_onto_active_draft(monkeypatch):
    """``/location`` must not leave /session/live on the previous draft scene."""
    from api import play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    try:
        entry = _runtime_entry(turn=3, scenes=["Crossing Gate"], active=0)
        live = {
            "characters": [{"name": "Hero", "state": {"stats": {"hp": 10, "max_hp": 20}}}],
            "scene": "Ember Market",
            "chrono": {"enabled": True, "day": 1, "minutes": 500},
            "session_prefs": {},
        }
        GAME_SESSION["context"] = live
        GAME_SESSION["turn_log"] = [entry]
        GAME_SESSION["latest_turn_runtime"] = entry["_runtime"]

        monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "sid-slash")
        monkeypatch.setattr(pr, "write_mechanical_command_checkpoint", lambda _ctx: True)
        monkeypatch.setattr(pr, "enrich_turn_payload", lambda payload, _sid: payload)

        out = pr.persist_turn_from_data(
            "/location Ember Market",
            {
                "scene": "Ember Market",
                "characters": live["characters"],
                "panels": [{"type": "system", "text": "Scene location set to Ember Market."}],
                "diagnostics": {"command_mode": True},
            },
            {},
        )
        assert out.get("command_mode") is True
        assert out.get("scene") == "Ember Market"
        assert GAME_SESSION["turn_log"][-1]["drafts"][0]["scene"] == "Ember Market"
        assert GAME_SESSION["turn_log"][-1]["_runtime"]["draft_contexts"][0]["scene"] == (
            "Ember Market"
        )
        from api.play_runtime import hud_context_for_session_live

        hud = hud_context_for_session_live(GAME_SESSION["context"], GAME_SESSION["turn_log"])
        assert hud.get("scene") == "Ember Market"
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_draft_select_keeps_unlock_location_on_outgoing_take(monkeypatch):
    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    try:
        entry = _runtime_entry(turn=5, scenes=["Driveway", "Driveway", "Driveway"], active=2)
        # Live RAM already reflects Unlock edit on draft 3 (index 2), but slot not flushed yet.
        live = copy.deepcopy(entry["_runtime"]["draft_contexts"][2])
        live["scene"] = "Crossing Gate"
        live["chrono"] = {"enabled": True, "day": 3, "minutes": 660}
        GAME_SESSION["context"] = live
        GAME_SESSION["turn_log"] = [entry]
        GAME_SESSION["analyst_generation"] = 1
        GAME_SESSION["latest_turn_runtime"] = entry["_runtime"]

        monkeypatch.setattr(
            "api.routers.play.sanitize_characters_for_client",
            lambda *a, **k: (a[0] if a else []),
        )
        monkeypatch.setattr(
            "api.routers.play.replace_turn_analyst_ledger",
            lambda **k: None,
        )
        monkeypatch.setattr(
            "api.routers.play._autosave_game_session_turn_log",
            lambda: "save-draft-select",
        )

        _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=1))
        assert GAME_SESSION["context"]["scene"] == "Driveway"
        assert GAME_SESSION["context"]["chrono"]["minutes"] == 480

        dcs = GAME_SESSION["turn_log"][-1]["_runtime"]["draft_contexts"]
        assert dcs[2]["scene"] == "Crossing Gate"
        assert dcs[2]["chrono"]["day"] == 3
        assert dcs[1]["scene"] == "Driveway"

        _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=2))
        assert GAME_SESSION["context"]["scene"] == "Crossing Gate"
        assert GAME_SESSION["context"]["chrono"]["day"] == 3
        assert GAME_SESSION["context"]["chrono"]["minutes"] == 660
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_play_prefs_scene_writes_active_draft_slot(monkeypatch):
    from fastapi.testclient import TestClient

    import api as api_mod
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    try:
        entry = _runtime_entry(turn=2, scenes=["Driveway", "Driveway"], active=1)
        GAME_SESSION["context"] = copy.deepcopy(entry["_runtime"]["draft_contexts"][1])
        GAME_SESSION["turn_log"] = [entry]
        GAME_SESSION["latest_turn_runtime"] = entry["_runtime"]
        GAME_SESSION["session_id"] = "test-session"

        def _fake_commit(ctx, label, source="api_session"):
            ctx["scene"] = str(label)
            return {"label": str(label)}

        monkeypatch.setattr(
            "engine.presence.boundary.commit_scene_with_side_effects",
            _fake_commit,
        )
        monkeypatch.setattr(
            "api.routers.session.save_session",
            lambda *a, **k: "test-session",
        )

        client = TestClient(api_mod.app)
        r = client.post("/api/session/play_prefs", json={"scene": "Crossing Gate", "day": 4, "minutes": 840})

        assert r.status_code == 200, r.text
        dcs = GAME_SESSION["turn_log"][-1]["_runtime"]["draft_contexts"]
        assert dcs[0]["scene"] == "Driveway"
        assert dcs[1]["scene"] == "Crossing Gate"
        assert dcs[1]["chrono"]["day"] == 4
        assert dcs[1]["chrono"]["minutes"] == 840
        assert GAME_SESSION["turn_log"][-1]["drafts"][1]["scene"] == "Crossing Gate"
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()
