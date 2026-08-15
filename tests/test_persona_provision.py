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


def test_a_world_holds_several_personas(isolated_persona):
    """Separate chats in one world can each play a different persona."""
    cs.save_library_character("player_two", {"type": "persona", "name": "Alt", "personality": "Quiet."})
    library_manager.provision_persona_world_instance("camp", "player_one")
    library_manager.provision_persona_world_instance("camp", "player_two")

    from engine.player_instance import list_persona_instances_for_world

    assert [row["char_id"] for row in list_persona_instances_for_world("camp")] == [
        "player_two",
        "player_one",
    ]
    for pid in ("player_one", "player_two"):
        assert (isolated_persona / "worlds" / "camp" / "characters" / f"{pid}.json").is_file()


def test_each_persona_keeps_its_own_world_mechanics(isolated_persona):
    """Instances must not share a patch — one persona's stats can't leak to another."""
    cs.save_library_character("player_two", {"type": "persona", "name": "Alt", "personality": "Quiet."})
    library_manager.provision_persona_world_instance("camp", "player_one")
    library_manager.provision_persona_world_instance("camp", "player_two")

    library_manager.save_studio_character(
        "camp",
        "player_one",
        {
            "type": "persona",
            "name": "You",
            "personality": "Curious.",
            "state": {"stats": {"hp": 42, "max_hp": 100, "energy": 100, "max_energy": 100}},
        },
    )

    one = library_manager.load_character("camp", "player_one")
    two = library_manager.load_character("camp", "player_two")
    assert one["state"]["stats"]["hp"] == 42
    assert two["state"]["stats"]["hp"] == 100
    assert two["name"] == "Alt"


def test_unlink_persona_instance_removes_world_entry(isolated_persona):
    library_manager.provision_persona_world_instance("camp", "player_one")
    path = isolated_persona / "worlds" / "camp" / "characters" / "player_one.json"
    assert path.is_file()

    assert library_manager.unlink_character("camp", "player_one") is True
    assert not path.is_file()

    from engine.player_instance import list_persona_instances_for_world

    assert list_persona_instances_for_world("camp") == []


def test_default_persona_flag_is_exclusive(isolated_persona):
    cs.save_library_character("player_two", {"type": "persona", "name": "Alt", "personality": "Quiet."})
    library_manager.save_studio_character(
        "standalone",
        "player_one",
        {"type": "persona", "name": "You", "personality": "Curious.", "default_persona": True},
    )
    assert library_manager.get_default_persona_id() == "player_one"

    one = json.loads(
        (isolated_persona / "library" / "characters" / "player_one.json").read_text(encoding="utf-8"),
    )
    two = json.loads(
        (isolated_persona / "library" / "characters" / "player_two.json").read_text(encoding="utf-8"),
    )
    assert one.get("default_persona") is True
    assert "default_persona" not in two

    library_manager.save_studio_character(
        "standalone",
        "player_two",
        {"type": "persona", "name": "Alt", "personality": "Quiet.", "default_persona": True},
    )
    assert library_manager.get_default_persona_id() == "player_two"
    one = json.loads(
        (isolated_persona / "library" / "characters" / "player_one.json").read_text(encoding="utf-8"),
    )
    two = json.loads(
        (isolated_persona / "library" / "characters" / "player_two.json").read_text(encoding="utf-8"),
    )
    assert "default_persona" not in one
    assert two.get("default_persona") is True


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
