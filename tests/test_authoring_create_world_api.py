"""Regression: create-world accepts a JSON body and does not keep a partial tree."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from fastapi import HTTPException

from api._app_main import app
from api.routers.authoring import AuthoringCreateWorld, authoring_create_world
from engine import authoring as authoring_mod
from engine.authoring import create_world_bundle


@pytest.fixture
def isolated_worlds(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True)
    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    return worlds


def _create(slug: str, display: str, *, overwrite: bool = False):
    return authoring_create_world(
        AuthoringCreateWorld(world_slug=slug, display_name=display, overwrite=overwrite)
    )


def _post_create(payload: dict):
    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/api/authoring/create-world", json=payload)

    return asyncio.run(_run())


def _plant_neighbors(worlds: Path) -> None:
    sibling = worlds / "kept_world"
    sibling.mkdir()
    (sibling / "config.json").write_text('{"world_name": "Kept"}', encoding="utf-8")
    (sibling / "note.txt").write_text("keep-sibling", encoding="utf-8")
    (worlds / "root_note.txt").write_text("keep-root", encoding="utf-8")


def _assert_neighbors(worlds: Path) -> None:
    assert worlds.is_dir()
    assert (worlds / "root_note.txt").read_text(encoding="utf-8") == "keep-root"
    sibling = worlds / "kept_world"
    assert (sibling / "note.txt").read_text(encoding="utf-8") == "keep-sibling"
    assert json.loads((sibling / "config.json").read_text(encoding="utf-8"))["world_name"] == "Kept"


def _fail_named_write(real, file_name: str, slug: str, message: str):
    def _write(path, data, **kwargs):
        target = Path(path)
        if target.name == file_name and target.parent.name == slug:
            raise OSError(message)
        return real(path, data, **kwargs)

    return _write


def test_authoring_create_world_accepts_json_body(isolated_worlds):
    res = _post_create(
        {
            "world_slug": "api_test_world",
            "display_name": "API Test World",
            "system_directive": "",
            "narrator_style": "",
            "setting_blob": "",
            "overwrite": False,
        }
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"status": "created", "world": "api_test_world"}
    world = isolated_worlds / "api_test_world"
    assert (world / "config.json").is_file()
    assert (world / "world.json").is_file()
    assert (world / "characters.json").is_file()
    assert (world / "techniques.json").is_file()
    assert (world / "tracks").is_dir()


def test_complete_world_still_conflicts_and_overwrite_rewrites(isolated_worlds):
    _plant_neighbors(isolated_worlds)
    res = _post_create({"world_slug": "live_world", "display_name": "Live", "overwrite": False})
    assert res.status_code == 200, res.text
    world = isolated_worlds / "live_world"
    (world / "KEEP.txt").write_text("keep-live", encoding="utf-8")
    cfg_before = (world / "config.json").read_text(encoding="utf-8")

    with pytest.raises(HTTPException) as conflict:
        _create("live_world", "Other")
    assert conflict.value.status_code == 409
    res = _post_create({"world_slug": "live_world", "display_name": "Other", "overwrite": False})
    assert res.status_code == 409
    assert (world / "config.json").read_text(encoding="utf-8") == cfg_before
    assert (world / "KEEP.txt").read_text(encoding="utf-8") == "keep-live"
    _assert_neighbors(isolated_worlds)

    res = _post_create({"world_slug": "live_world", "display_name": "Rewritten", "overwrite": True})
    assert res.status_code == 200, res.text
    cfg = json.loads((world / "config.json").read_text(encoding="utf-8"))
    assert cfg["world_name"] == "Rewritten"
    assert (world / "KEEP.txt").read_text(encoding="utf-8") == "keep-live"
    assert (world / "world.json").is_file()
    _assert_neighbors(isolated_worlds)


def test_failed_create_before_config_rolls_back_only_the_new_directory(isolated_worlds, monkeypatch):
    _plant_neighbors(isolated_worlds)
    real = authoring_mod.write_json_atomic
    monkeypatch.setattr(
        authoring_mod,
        "write_json_atomic",
        _fail_named_write(real, "config.json", "fresh_world", "config write failed"),
    )

    with pytest.raises(OSError, match="config write failed"):
        create_world_bundle(
            "fresh_world",
            "Fresh",
            system_directive="",
            narrator_style="",
            setting_blob="",
        )
    assert not (isolated_worlds / "fresh_world").exists()
    _assert_neighbors(isolated_worlds)

    with pytest.raises(OSError, match="config write failed"):
        _create("fresh_world", "Fresh")
    assert not (isolated_worlds / "fresh_world").exists()
    _assert_neighbors(isolated_worlds)

    monkeypatch.setattr(authoring_mod, "write_json_atomic", real)
    res = _post_create({"world_slug": "fresh_world", "display_name": "Fresh", "overwrite": False})
    assert res.status_code == 200, res.text
    world = isolated_worlds / "fresh_world"
    assert (world / "config.json").is_file()
    assert (world / "world.json").is_file()
    assert (world / "characters.json").is_file()
    assert (world / "techniques.json").is_file()
    assert (world / "tracks").is_dir()
    _assert_neighbors(isolated_worlds)


def test_failed_create_after_config_write_is_not_a_conflict_on_retry(isolated_worlds, monkeypatch):
    _plant_neighbors(isolated_worlds)
    real = authoring_mod.write_json_atomic
    monkeypatch.setattr(
        authoring_mod,
        "write_json_atomic",
        _fail_named_write(real, "world.json", "fresh_world", "world write failed"),
    )

    with pytest.raises(OSError, match="world write failed"):
        _create("fresh_world", "Fresh")
    assert not (isolated_worlds / "fresh_world").exists()
    _assert_neighbors(isolated_worlds)

    monkeypatch.setattr(authoring_mod, "write_json_atomic", real)
    res = _post_create({"world_slug": "fresh_world", "display_name": "Fresh", "overwrite": False})
    assert res.status_code == 200, res.text
    assert (isolated_worlds / "fresh_world" / "config.json").is_file()
    assert (isolated_worlds / "fresh_world" / "world.json").is_file()
    _assert_neighbors(isolated_worlds)


def test_preexisting_partial_tree_is_not_deleted_or_a_conflict(isolated_worlds, monkeypatch):
    _plant_neighbors(isolated_worlds)
    partial = isolated_worlds / "partial_world"
    partial.mkdir()
    (partial / "KEEP.txt").write_text("mine", encoding="utf-8")
    real = authoring_mod.write_json_atomic
    monkeypatch.setattr(
        authoring_mod,
        "write_json_atomic",
        _fail_named_write(real, "config.json", "partial_world", "config write failed"),
    )

    with pytest.raises(OSError, match="config write failed"):
        _create("partial_world", "Partial")
    assert partial.is_dir()
    assert (partial / "KEEP.txt").read_text(encoding="utf-8") == "mine"
    assert not (partial / "config.json").exists()
    _assert_neighbors(isolated_worlds)

    monkeypatch.setattr(authoring_mod, "write_json_atomic", real)
    res = _post_create({"world_slug": "partial_world", "display_name": "Partial", "overwrite": False})
    assert res.status_code == 200, res.text
    assert (partial / "KEEP.txt").read_text(encoding="utf-8") == "mine"
    assert (partial / "config.json").is_file()
    assert (partial / "world.json").is_file()
    _assert_neighbors(isolated_worlds)


def test_failed_overwrite_does_not_delete_existing_world(isolated_worlds, monkeypatch):
    _plant_neighbors(isolated_worlds)
    res = _post_create({"world_slug": "live_world", "display_name": "Live", "overwrite": False})
    assert res.status_code == 200, res.text
    world = isolated_worlds / "live_world"
    (world / "KEEP.txt").write_text("keep-live", encoding="utf-8")
    world_json = (world / "world.json").read_text(encoding="utf-8")
    real = authoring_mod.write_json_atomic
    monkeypatch.setattr(
        authoring_mod,
        "write_json_atomic",
        _fail_named_write(real, "world.json", "live_world", "world write failed"),
    )

    with pytest.raises(OSError, match="world write failed"):
        _create("live_world", "Changed", overwrite=True)
    assert world.is_dir()
    assert (world / "KEEP.txt").read_text(encoding="utf-8") == "keep-live"
    assert (world / "world.json").read_text(encoding="utf-8") == world_json
    assert (world / "config.json").is_file()
    _assert_neighbors(isolated_worlds)

    monkeypatch.setattr(authoring_mod, "write_json_atomic", real)
    res = _post_create({"world_slug": "live_world", "display_name": "Nope", "overwrite": False})
    assert res.status_code == 409
    assert (world / "KEEP.txt").read_text(encoding="utf-8") == "keep-live"
    _assert_neighbors(isolated_worlds)
