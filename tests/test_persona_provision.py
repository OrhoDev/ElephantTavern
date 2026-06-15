"""Persona world instantiation (IDEAL §3.1)."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.studio import library_manager
from engine.studio import world_authoring


@pytest.fixture
def isolated_persona(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    lib = tmp_path / "library"
    lib.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)
    monkeypatch.setattr(library_manager, "WORLDS_DIR", worlds)
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", worlds)

    for wid in ("standalone", "camp"):
        wdir = worlds / wid
        wdir.mkdir()
        cfg = {"world_name": wid}
        if wid == "camp":
            cfg["system_math"] = {"base_max_health": 100, "base_max_energy": 100}
        (wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (wdir / "world.json").write_text("{}", encoding="utf-8")

    cs.save_library_character("player_one", {"type": "persona", "name": "You", "personality": "Curious."})
    yield tmp_path


def test_provision_persona_creates_linked_patch(isolated_persona):
    out = library_manager.provision_persona_world_instance("camp", "player_one")
    assert out["status"] == "provisioned"
    path = isolated_persona / "worlds" / "camp" / "characters" / "player_one.json"
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["_link"] == "player_one"
    assert data["_patch"]["type"] == "persona"
    assert data["_patch"]["persona_instance"] is True
    assert data["_patch"]["state"]["stats"]["hp"] == 100
    assert out["character"]["personality"] == "Curious."

    again = library_manager.provision_persona_world_instance("camp", "player_one")
    assert again["status"] == "exists"


def test_cannot_link_persona_via_link_api(isolated_persona):
    with pytest.raises(ValueError, match="Persona"):
        library_manager.link_character_to_world("camp", "player_one")


def test_only_one_persona_per_world(isolated_persona):
    cs.save_library_character("player_two", {"type": "persona", "name": "Alt", "personality": "Quiet."})
    library_manager.provision_persona_world_instance("camp", "player_one")
    with pytest.raises(ValueError, match="already has a player persona"):
        library_manager.provision_persona_world_instance("camp", "player_two")


def test_save_persona_world_splits_mind_and_mechanics_patch(isolated_persona):
    library_manager.provision_persona_world_instance("camp", "player_one")
    library_manager.save_studio_character(
        "camp",
        "player_one",
        {
            "type": "persona",
            "name": "You",
            "personality": "Bold and curious.",
            "speech_style": "Casual.",
            "appearance": "Tall.",
            "base_techniques": ["black_flash"],
            "inventory": [{"id": "katana", "qty": 1}],
            "world_fields": {"grade": "grade_2"},
            "state": {"stats": {"hp": 80, "max_hp": 100, "energy": 50, "max_energy": 100}},
            "goals": ["Survive"],
        },
    )

    lib = json.loads(
        (isolated_persona / "library" / "characters" / "player_one.json").read_text(encoding="utf-8"),
    )
    assert lib["personality"] == "Bold and curious."
    assert "base_techniques" not in lib
    assert "inventory" not in lib

    world_entry = json.loads(
        (isolated_persona / "worlds" / "camp" / "characters" / "player_one.json").read_text(encoding="utf-8"),
    )
    patch = world_entry["_patch"]
    assert patch.get("base_techniques_append") == ["black_flash"] or patch.get("base_techniques") == ["black_flash"]
    inv = patch.get("inventory_append") or patch.get("inventory") or []
    assert inv == [{"id": "katana", "qty": 1}]
    assert patch["world_fields"]["grade"] == "grade_2"
    assert patch["state"]["stats"]["hp"] == 80
    assert "personality" not in patch
