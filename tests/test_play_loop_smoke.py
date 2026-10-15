"""Play-loop smoke tests that do not require live LLM keys."""
from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path

import httpx
from fastapi.routing import APIRoute

from api._app_main import GAME_SESSION, app
from engine.pipeline import _extract_narration_from_response
from engine.studio.world_authoring import load_locations, load_scenarios


async def _client_get(path: str):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


async def _client_post(path: str, json: dict):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=json)


def test_health_and_home_catalog():
    ping = asyncio.run(_client_get("/api/ping"))
    assert ping.status_code == 200

    catalog = asyncio.run(_client_get("/api/home/catalog"))
    assert catalog.status_code == 200
    assert "ashfall" in catalog.text.lower()


def test_ashfall_showcase_has_locations_and_scenarios():
    locs = load_locations("ashfall_crossing")
    scenarios = load_scenarios("ashfall_crossing")
    assert len(locs) >= 4
    assert any("gate" in str(x.get("name") or "").lower() for x in locs)
    assert len(scenarios) >= 2
    assert any("ash arrives" in str(s.get("title") or "").lower() for s in scenarios)
    assert any("crossing" in str(s.get("scenario") or "").lower() for s in scenarios)
    assert (Path("worlds") / "ashfall_crossing" / "cover" / "cover.png").is_file()


def test_init_ashfall_and_slash_command_without_llm():
    GAME_SESSION.clear()

    init = asyncio.run(
        _client_post(
            "/api/init",
            {
                "world": "ashfall_crossing",
                "mode": "api",
                "characters": ["jordan_reed", "ren_carver"],
                "user_character": "jordan_reed",
                "persona_id": "jordan_reed",
                "scene": "Crossing Gate",
                "play_profile": "casual",
                "starting_scenario": (
                    "Ash drifts over the crossing. The night bell hasn't rung yet, "
                    "and someone is already arguing about tolls at the gate."
                ),
                "systems": {"techniques": False, "lore": True},
            },
        )
    )
    assert init.status_code == 200, init.text
    assert GAME_SESSION.get("context")


def test_init_applies_starting_atmosphere_fields():
    GAME_SESSION.clear()
    init = asyncio.run(
        _client_post(
            "/api/init",
            {
                "world": "ashfall_crossing",
                "mode": "api",
                "characters": ["jordan_reed"],
                "user_character": "jordan_reed",
                "persona_id": "jordan_reed",
                "scene": "Crossing Gate",
                "play_profile": "adaptive",
                "start_day": 3,
                "start_clock_minutes": 19 * 60 + 30,
                "start_weekday": 4,
                "weather": "light ash fall",
                "temp": "cold",
            },
        )
    )
    assert init.status_code == 200, init.text
    ctx = GAME_SESSION.get("context") or {}
    ch = ctx.get("chrono") or {}
    sp = ctx.get("session_prefs") or {}
    assert ch.get("day") == 3
    assert ch.get("minutes") == 19 * 60 + 30
    assert int(ch.get("start_weekday", 0)) == 4
    assert sp.get("weather") == "light ash fall"
    assert sp.get("temp") == "cold"

    turn = asyncio.run(_client_post("/api/turn", {"user_input": "/help", "stream": False}))
    assert turn.status_code == 200, turn.text
    data = turn.json()
    assert not data.get("error"), data
    assert data.get("diagnostics", {}).get("command_mode") or (data.get("panels") or [])


def test_provider_failed_string_not_treated_as_prose():
    text, diag = _extract_narration_from_response("[All providers failed for task 'narrator']")
    assert diag.get("error") == "provider_error"
    assert "All providers failed" in text


def test_no_duplicate_critical_play_routes():
    counts = Counter()
    for route in app.routes:
        if isinstance(route, APIRoute):
            counts[(frozenset(route.methods), route.path)] += 1
    dups = [k for k, v in counts.items() if v > 1]
    assert dups == [], f"Duplicate routes still registered: {dups}"
