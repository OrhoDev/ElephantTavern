"""Library character linking into worlds (stub + override model)."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.studio import library_manager
from engine.studio import world_authoring


@pytest.fixture
def isolated_library_worlds(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)
    monkeypatch.setattr(library_manager, "WORLDS_DIR", worlds)
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", worlds)

    lib_dir = tmp_path / "library"
    lib_dir.mkdir(parents=True, exist_ok=True)
    (lib_dir / "characters.json").write_text(
        json.dumps(
            {
                "maki": {
                    "name": "Guild Officer Kesh",
                    "personality": "Blunt.",
                    "speech_style": "Direct.",
                },
                "player_shell": {
                    "type": "persona",
                    "name": "You",
                    "personality": "Curious.",
                },
            }
        ),
        encoding="utf-8",
    )

    for wid in ("standalone", "ashfall_crossing", "mha"):
        wdir = worlds / wid
        wdir.mkdir()
        (wdir / "config.json").write_text(json.dumps({"world_name": wid}), encoding="utf-8")
        (wdir / "characters.json").write_text("{}", encoding="utf-8")

    yield worlds


def test_link_character_adds_stub_without_copying_library(isolated_library_worlds):
    out = library_manager.link_character_to_world("ashfall_crossing", "maki")
    assert out["status"] == "linked"
    assert out["link_mode"] == "stub"

    stub_path = isolated_library_worlds / "ashfall_crossing" / "characters" / "maki.json"
    assert stub_path.is_file()
    assert json.loads(stub_path.read_text(encoding="utf-8")) == {"_link": "maki"}

    lib_chars = json.loads((isolated_library_worlds.parent / "library" / "characters.json").read_text(encoding="utf-8"))
    assert lib_chars["maki"]["name"] == "Guild Officer Kesh"

    merged = library_manager.load_character("ashfall_crossing", "maki")
    assert merged["name"] == "Guild Officer Kesh"
    assert merged["personality"] == "Blunt."


def test_link_same_character_into_multiple_worlds(isolated_library_worlds):
    library_manager.link_character_to_world("ashfall_crossing", "maki")
    library_manager.link_character_to_world("mha", "maki")

    assert library_manager.worlds_linked_to_character("maki") == ["ashfall_crossing", "mha"]
    index = cs.build_worlds_linked_index()
    assert cs.worlds_linked_to_character("maki", index=index) == ["ashfall_crossing", "mha"]
    assert library_manager.character_link_mode("ashfall_crossing", "maki") == "stub"
    assert library_manager.character_link_mode("mha", "maki") == "stub"


def test_world_override_fork_does_not_change_library(isolated_library_worlds):
    library_manager.link_character_to_world("ashfall_crossing", "maki")
    library_manager.save_studio_character(
        "ashfall_crossing",
        "maki",
        {"name": "Guild Officer Kesh", "personality": "JJK timeline variant.", "is_override": True},
        is_override=True,
    )

    assert library_manager.character_link_mode("ashfall_crossing", "maki") == "override"
    jjk_maki = library_manager.load_character("ashfall_crossing", "maki")
    assert jjk_maki["personality"] == "JJK timeline variant."

    base = library_manager.load_character("standalone", "maki")
    assert base["personality"] == "Blunt."


def test_link_is_idempotent(isolated_library_worlds):
    library_manager.link_character_to_world("ashfall_crossing", "maki")
    again = library_manager.link_character_to_world("ashfall_crossing", "maki")
    assert again["status"] == "already_linked"


def test_cannot_link_persona(isolated_library_worlds):
    with pytest.raises(ValueError, match="Persona"):
        library_manager.link_character_to_world("ashfall_crossing", "player_shell")


def test_unlink_removes_stub_only(isolated_library_worlds):
    library_manager.link_character_to_world("ashfall_crossing", "maki")
    assert library_manager.unlink_character("ashfall_crossing", "maki") is True
    assert library_manager.character_link_mode("ashfall_crossing", "maki") == "missing"
    assert library_manager.load_character("standalone", "maki")["name"] == "Guild Officer Kesh"
