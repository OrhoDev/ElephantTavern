"""Promote world character to library (IDEAL §3.2)."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.studio import library_manager
from engine.studio import world_authoring


@pytest.fixture
def isolated_promote(tmp_path, monkeypatch):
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

    cs.save_library_character("hero", {"name": "Hero", "personality": "Brave."})
    library_manager.link_character_to_world("camp", "hero")
    library_manager.save_studio_character(
        "camp",
        "hero",
        {
            "name": "Hero",
            "personality": "Brave.",
            "world_fields": {"rank": "Veteran"},
            "base_techniques": ["power-slam"],
            "inventory": [],
        },
        is_override=False,
    )
    yield tmp_path


def test_promote_creates_new_library_card(isolated_promote):
    out = library_manager.promote_world_character_to_library("camp", "hero")
    assert out["status"] == "promoted"
    promoted_id = out["char_id"]
    assert promoted_id.endswith("_matured")
    card = cs.load_library_character(promoted_id)
    assert card["world_fields"]["rank"] == "Veteran"
    assert "power-slam" in card.get("base_techniques", [])
    assert card.get("type", "character") == "character"
