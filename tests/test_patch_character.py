"""Regression: god-mode /api/context/patch_character must not 500 on short names."""
from __future__ import annotations

import asyncio

import httpx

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
