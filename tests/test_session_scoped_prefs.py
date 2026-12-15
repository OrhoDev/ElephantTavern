"""Customization / Look prefs are session-scoped, not draft-scoped."""

from __future__ import annotations

import copy


def test_overlay_session_scoped_prefs_copies_look_keys():
    from api.routers.session_prefs import overlay_session_scoped_prefs

    source = {
        "session_prefs": {
            "hp_color": "#ff0000",
            "energy_color": "#00ff00",
            "narration_verbosity": "rich",
            "prose_format": "quotes",
        },
        "response_length": "long",
    }
    target = {
        "session_prefs": {
            "hp_color": "#111111",
            "energy_color": "#222222",
            "narration_verbosity": "minimal",
            "prose_format": "asterisk",
            "weather": "fog",
        },
        "scene": "Hall",
    }
    overlay_session_scoped_prefs(source, target)
    sp = target["session_prefs"]
    assert sp["hp_color"] == "#ff0000"
    assert sp["energy_color"] == "#00ff00"
    assert sp["narration_verbosity"] == "rich"
    assert sp["prose_format"] == "quotes"
    assert sp["weather"] == "fog"  # not in source → untouched
    assert target["scene"] == "Hall"
    assert target["response_length"] == "long"


def test_propagate_updates_pre_and_draft_contexts():
    from api.routers.session_prefs import propagate_session_scoped_prefs_to_drafts

    live = {"session_prefs": {"hp_color": "#aabbcc", "energy_color": "#ddeeff"}}
    draft0 = {"session_prefs": {"hp_color": "#000000"}, "scene": "A"}
    draft1 = {"session_prefs": {"hp_color": "#ffffff"}, "scene": "B"}
    pre = {"session_prefs": {"hp_color": "#123456"}, "scene": "Seed"}
    turn_log = [
        {
            "turn": 1,
            "_runtime": {
                "pre_context": pre,
                "draft_contexts": [draft0, draft1],
            },
        }
    ]
    propagate_session_scoped_prefs_to_drafts(live, turn_log)
    assert pre["session_prefs"]["hp_color"] == "#aabbcc"
    assert draft0["session_prefs"]["hp_color"] == "#aabbcc"
    assert draft1["session_prefs"]["hp_color"] == "#aabbcc"
    assert draft0["scene"] == "A"
    assert draft1["scene"] == "B"


def test_draft_select_keeps_live_hp_color(monkeypatch):
    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    try:
        live = {
            "characters": [],
            "scene": "LiveHall",
            "session_prefs": {
                "hp_color": "#c44536",
                "energy_color": "#2d6a4f",
                "prose_format": "quotes",
            },
        }
        stale0 = {
            "characters": [],
            "scene": "Draft0",
            "session_prefs": {
                "hp_color": "#111111",
                "energy_color": "#222222",
                "prose_format": "asterisk",
            },
        }
        stale1 = {
            "characters": [],
            "scene": "Draft1",
            "session_prefs": {
                "hp_color": "#333333",
                "energy_color": "#444444",
                "prose_format": "asterisk",
            },
        }
        entry = {
            "turn": 3,
            "active_draft_index": 1,
            "drafts": [
                {"narration": "a", "diagnostics": {}},
                {"narration": "b", "diagnostics": {}},
            ],
            "_runtime": {
                "turn": 3,
                "draft_contexts": [copy.deepcopy(stale0), copy.deepcopy(stale1)],
            },
        }
        GAME_SESSION["context"] = live
        GAME_SESSION["turn_log"] = [entry]
        GAME_SESSION["analyst_generation"] = 1
        GAME_SESSION["latest_turn_runtime"] = entry["_runtime"]

        monkeypatch.setattr(
            "api.routers.play.sanitize_characters_for_client",
            lambda *a, **k: [],
        )
        monkeypatch.setattr(
            "api.routers.play.replace_turn_analyst_ledger",
            lambda **k: None,
        )
        monkeypatch.setattr(
            "api.routers.play._autosave_game_session_turn_log",
            lambda: "save-draft-select",
        )

        _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=0))
        ctx = GAME_SESSION["context"]
        assert ctx["scene"] == "Draft0"
        sp = ctx.get("session_prefs") or {}
        assert sp.get("hp_color") == "#c44536"
        assert sp.get("energy_color") == "#2d6a4f"
        assert sp.get("prose_format") == "quotes"
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_play_prefs_color_propagates_to_draft_snapshots():
    from fastapi.testclient import TestClient

    import api as api_mod
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    try:
        draft = {"session_prefs": {"hp_color": "#000000"}, "scene": "Hall"}
        GAME_SESSION["context"] = {
            "characters": [],
            "scene": "Hall",
            "session_prefs": {},
            "chrono": {},
        }
        GAME_SESSION["turn_log"] = [
            {
                "turn": 1,
                "_runtime": {
                    "pre_context": {"session_prefs": {"hp_color": "#111111"}},
                    "draft_contexts": [draft],
                },
            }
        ]
        client = TestClient(api_mod.app)
        r = client.post(
            "/api/session/play_prefs",
            json={"hp_color": "#ff5500", "energy_color": "#00aaff"},
        )
        assert r.status_code == 200
        live_sp = GAME_SESSION["context"]["session_prefs"]
        assert live_sp["hp_color"] == "#ff5500"
        assert live_sp["energy_color"] == "#00aaff"
        runtime = GAME_SESSION["turn_log"][-1]["_runtime"]
        assert runtime["draft_contexts"][0]["session_prefs"]["hp_color"] == "#ff5500"
        assert runtime["pre_context"]["session_prefs"]["hp_color"] == "#ff5500"
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()
