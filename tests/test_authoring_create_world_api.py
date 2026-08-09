"""Regression: create-world must accept JSON body (AuthoringCreateWorld model)."""

import asyncio

import httpx
import pytest

from api._app_main import app


@pytest.fixture
def isolated_worlds(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True)
    import engine.authoring as authoring_mod

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    return worlds


def test_authoring_create_world_accepts_json_body(isolated_worlds):
    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/authoring/create-world",
                json={
                    "world_slug": "api_test_world",
                    "display_name": "API Test World",
                    "system_directive": "",
                    "narrator_style": "",
                    "setting_blob": "",
                    "overwrite": False,
                },
            )

    res = asyncio.run(_run())
    assert res.status_code == 200, res.text
    assert res.json() == {"status": "created", "world": "api_test_world"}
    assert (isolated_worlds / "api_test_world" / "config.json").is_file()
