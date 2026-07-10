"""New world bundles ship with mechanics/lore on and empty allow-lists."""

import json

import pytest

from engine import authoring as authoring_mod
from engine._authoring import create_world_bundle


@pytest.fixture
def isolated_worlds(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True)
    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    return worlds


def test_create_world_bundle_default_flags(isolated_worlds):
    create_world_bundle(
        "fresh_world",
        "Fresh World",
        system_directive="Test.",
        narrator_style="Clear.",
        setting_blob="A test setting.",
    )
    cfg_path = isolated_worlds / "fresh_world" / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert cfg.get("mechanics") is True
    assert cfg.get("lore") is True
    assert cfg.get("techniques") == []
    assert cfg.get("items") == []
