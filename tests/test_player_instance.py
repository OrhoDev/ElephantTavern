"""World-bound persona instances."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.player_instance import (
    build_persona_instance_patch,
    default_stats_from_system_math,
    hydrate_persona_instance_in_state,
)
from engine.state_manager import StateManager
from engine.studio import library_manager
from engine.studio import world_authoring


@pytest.fixture
def isolated_instance_world(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    lib = tmp_path / "library"
    lib.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)
    monkeypatch.setattr(library_manager, "WORLDS_DIR", worlds)
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", worlds)

    wid = "camp"
    wdir = worlds / wid
    wdir.mkdir()
    (wdir / "config.json").write_text(
        json.dumps(
            {
                "world_name": "Camp",
                "system_math": {"base_max_health": 120, "base_max_energy": 80},
            }
        ),
        encoding="utf-8",
    )
    (wdir / "world.json").write_text("{}", encoding="utf-8")

    cs.save_library_character(
        "player_one",
        {"type": "persona", "name": "You", "personality": "Curious."},
    )
    yield wid


def test_default_stats_from_system_math():
    stats = default_stats_from_system_math({"base_max_health": 90, "base_max_energy": 40})
    assert stats["hp"] == 90
    assert stats["max_hp"] == 90
    assert stats["energy"] == 40


def test_build_persona_instance_patch_default_stats(isolated_instance_world):
    patch = build_persona_instance_patch(isolated_instance_world)
    assert patch["persona_instance"] is True
    assert patch["base_techniques"] == []
    assert patch["goals"] == []
    assert patch["state"]["stats"]["hp"] == 120


def test_build_persona_instance_patch_fill_missing(isolated_instance_world):
    existing = {"base_techniques": ["custom-tech"], "state": {"stats": {"hp": 50, "max_hp": 50}}}
    patch = build_persona_instance_patch(isolated_instance_world, existing, fill_missing_only=True)
    assert patch["base_techniques"] == ["custom-tech"]
    assert patch["state"]["stats"]["hp"] == 50
    assert patch["goals"] == []


def test_hydrate_persona_instance_in_state(isolated_instance_world):
    library_manager.provision_persona_world_instance(isolated_instance_world, "player_one")
    state = StateManager(world_name=isolated_instance_world)
    merged = hydrate_persona_instance_in_state(state, isolated_instance_world, "player_one")
    assert merged is not None
    assert merged.get("persona_instance") is True
    assert merged.get("base_techniques") == []
    assert state.characters["player_one"]["personality"] == "Curious."
