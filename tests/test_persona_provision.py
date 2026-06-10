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
        (wdir / "config.json").write_text(json.dumps({"world_name": wid}), encoding="utf-8")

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

    again = library_manager.provision_persona_world_instance("camp", "player_one")
    assert again["status"] == "exists"


def test_cannot_link_persona_via_link_api(isolated_persona):
    with pytest.raises(ValueError, match="Persona"):
        library_manager.link_character_to_world("camp", "player_one")
