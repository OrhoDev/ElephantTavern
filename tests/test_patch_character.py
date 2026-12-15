"""Regression: god-mode /api/context/patch_character must not 500 on short names."""
from __future__ import annotations

import asyncio
import copy

import httpx
import pytest

from api._app_main import GAME_SESSION, app


async def _post(path: str, json: dict):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=json)


def test_patch_character_short_name_updates_hp():
    GAME_SESSION.clear()

    init = asyncio.run(
        _post(
            "/api/init",
            {
                "world": "ashfall_crossing",
                "mode": "api",
                "characters": ["jordan_reed", "ren_carver"],
                "user_character": "jordan_reed",
                "persona_id": "jordan_reed",
                "scene": "Crossing Gate",
                "play_profile": "casual",
                "systems": {"techniques": False, "lore": True},
            },
        )
    )
    assert init.status_code == 200, init.text

    patched = asyncio.run(
        _post(
            "/api/context/patch_character",
            {"name": "Jordan", "hp": 88, "energy": 70},
        )
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()
    assert data.get("status") == "patched"

    ctx = GAME_SESSION.get("context") or {}
    jordan = next(
        (
            c
            for c in (ctx.get("characters") or [])
            if isinstance(c, dict) and "jordan" in str(c.get("name") or "").lower()
        ),
        None,
    )
    assert jordan is not None
    stats = ((jordan.get("state") or {}).get("stats") or {})
    assert int(stats.get("hp")) == 88
    assert int(stats.get("energy")) == 70


def test_patch_character_save_failure_is_not_success(monkeypatch):
    """A failed durable save must not report success, keep the edit, or push vitals."""
    from fastapi import HTTPException

    from api.routers.play import CharacterPatchBody, patch_character_state
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["analyst_generation"] = 2
    GAME_SESSION["session_id"] = "save-patch-fail"
    runtime = {
        "turn": 1,
        "user_input": "",
        "pre_context": {},
        "draft_contexts": [
            {
                "characters": [
                    {
                        "name": "Jordan",
                        "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
                    }
                ]
            }
        ],
        "degraded": False,
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 1,
            "active_draft_index": 0,
            "drafts": [
                {
                    "characters": [
                        {
                            "name": "Jordan",
                            "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
                        }
                    ]
                }
            ],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime
    GAME_SESSION["context"] = {
        "characters": [
            {
                "name": "Jordan",
                "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
            }
        ],
        "state_manager": object(),
        "turn_count": 1,
        "user_character": "Jordan",
        "world_state": "",
    }
    before_characters = copy.deepcopy(GAME_SESSION["context"]["characters"])
    before_latest = copy.deepcopy(GAME_SESSION["turn_log"][-1])
    before_runtime = copy.deepcopy(GAME_SESSION["latest_turn_runtime"])

    def _disk_full(*_args, **_kwargs):
        raise OSError("disk full")

    pushed = []

    def _record_push(*_args, **_kwargs):
        pushed.append(True)

    monkeypatch.setattr("api.routers.play.save_session", _disk_full)
    monkeypatch.setattr("engine.memory_store.push_state_to_db", _record_push)
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda *_a, **_k: "test")
    try:
        with pytest.raises(HTTPException) as raised:
            patch_character_state(CharacterPatchBody(name="Jordan", hp=12))
        assert raised.value.status_code == 500
        detail = str(raised.value.detail)
        assert "patched" not in detail.lower()
        assert "Could not save character changes" in detail
        assert GAME_SESSION.get("analyst_generation") == 2
        ctx = GAME_SESSION["context"]
        assert ctx["characters"] == before_characters
        assert "carried_sheets" not in ctx
        stats = (ctx["characters"][0].get("state") or {}).get("stats") or {}
        assert int(stats.get("hp")) == 40
        assert int(stats.get("energy")) == 10
        assert GAME_SESSION["turn_log"][-1] == before_latest
        assert GAME_SESSION.get("latest_turn_runtime") == before_runtime
        assert pushed == []
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_patch_character_pushes_vitals_only_after_save(monkeypatch):
    """Attribute rows are written only after the session document commits."""
    from api.routers.play import CharacterPatchBody, patch_character_state
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["analyst_generation"] = 2
    GAME_SESSION["session_id"] = "save-patch-ok"
    runtime = {
        "turn": 1,
        "user_input": "",
        "pre_context": {},
        "draft_contexts": [
            {
                "characters": [
                    {
                        "name": "Jordan",
                        "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
                    }
                ]
            }
        ],
        "degraded": False,
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 1,
            "active_draft_index": 0,
            "drafts": [
                {
                    "characters": [
                        {
                            "name": "Jordan",
                            "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
                        }
                    ]
                }
            ],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime
    GAME_SESSION["context"] = {
        "characters": [
            {
                "name": "Jordan",
                "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
            }
        ],
        "state_manager": object(),
        "turn_count": 1,
        "user_character": "Jordan",
        "world_state": "",
        "world": "test_world",
    }
    order = []
    pushed_hp = []

    def _save(*_args, **_kwargs):
        order.append("save")
        return "save-patch-ok"

    def _push(character, *_args, **_kwargs):
        order.append("push")
        stats = ((character or {}).get("state") or {}).get("stats") or {}
        pushed_hp.append(stats.get("hp"))

    monkeypatch.setattr("api.routers.play.save_session", _save)
    monkeypatch.setattr("engine.memory_store.push_state_to_db", _push)
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda *_a, **_k: "test")
    try:
        result = patch_character_state(CharacterPatchBody(name="Jordan", hp=12))
        assert result.get("status") == "patched"
        assert order == ["save", "push"]
        assert pushed_hp == [12]
        stats = (GAME_SESSION["context"]["characters"][0].get("state") or {}).get("stats") or {}
        assert int(stats.get("hp")) == 12
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_patch_character_push_failure_is_not_success(monkeypatch):
    """A failed vitals persist must not report patched or keep the live edit."""
    from fastapi import HTTPException

    from api.routers.play import CharacterPatchBody, patch_character_state
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["analyst_generation"] = 2
    GAME_SESSION["session_id"] = "save-patch-push-fail"
    runtime = {
        "turn": 1,
        "user_input": "",
        "pre_context": {},
        "draft_contexts": [
            {
                "characters": [
                    {
                        "name": "Jordan",
                        "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
                    }
                ]
            }
        ],
        "degraded": False,
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 1,
            "active_draft_index": 0,
            "drafts": [
                {
                    "characters": [
                        {
                            "name": "Jordan",
                            "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
                        }
                    ]
                }
            ],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime
    GAME_SESSION["context"] = {
        "characters": [
            {
                "name": "Jordan",
                "state": {"stats": {"hp": 40, "max_hp": 100, "energy": 10}},
            }
        ],
        "state_manager": object(),
        "turn_count": 1,
        "user_character": "Jordan",
        "world_state": "",
    }
    before_characters = copy.deepcopy(GAME_SESSION["context"]["characters"])
    saves = []

    def _save(*_args, **_kwargs):
        saves.append(copy.deepcopy(GAME_SESSION["context"]["characters"]))
        return "save-patch-push-fail"

    def _boom(*_args, **_kwargs):
        raise RuntimeError("mirror down")

    monkeypatch.setattr("api.routers.play.save_session", _save)
    monkeypatch.setattr("engine.memory_store.push_state_to_db", _boom)
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda *_a, **_k: "test")
    try:
        with pytest.raises(HTTPException) as raised:
            patch_character_state(CharacterPatchBody(name="Jordan", hp=12))
        assert raised.value.status_code == 500
        assert GAME_SESSION.get("analyst_generation") == 2
        assert GAME_SESSION["context"]["characters"] == before_characters
        assert int((GAME_SESSION["context"]["characters"][0]["state"]["stats"]).get("hp")) == 40
        assert len(saves) >= 2
        assert int((saves[-1][0]["state"]["stats"]).get("hp")) == 40
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()
