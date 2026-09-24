"""Auto-link character technique/item grants to world allow-lists on save."""

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.library_ops import ITEMS_FILE, LIBRARY_DIR, TECHNIQUES_FILE
from engine.studio import library_manager
from engine.studio import world_authoring
from engine.studio.library_manager import save_studio_character
from engine.studio.world_authoring import load_config


@pytest.fixture
def link_world(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    lib = tmp_path / "library"
    worlds.mkdir(parents=True)
    lib.mkdir(parents=True)

    wid = "link_test"
    wdir = worlds / wid
    wdir.mkdir()
    (wdir / "characters").mkdir()
    (wdir / "config.json").write_text(
        '{"world_name":"Link Test","mechanics":true,"lore":true,"techniques":[],"items":[]}',
        encoding="utf-8",
    )
    (wdir / "world.json").write_text('{"setting":"test"}', encoding="utf-8")
    (lib / "techniques.json").write_text(
        '{"test-strike":{"name":"Test Strike","used_by":[]}}',
        encoding="utf-8",
    )
    (lib / "items.json").write_text(
        '{"test-potion":{"name":"Test Potion","used_by":[]}}',
        encoding="utf-8",
    )

    for mod in (authoring_mod, cs, library_manager, world_authoring):
        monkeypatch.setattr(mod, "WORLDS_DIR", worlds)

    from engine import library_io as lib_io
    from engine import library_ops as lo

    monkeypatch.setattr(lo, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_io, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lo, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lo, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(lo, "ITEMS_FILE", lib / "items.json")
    monkeypatch.setattr(lib_io, "ITEMS_FILE", lib / "items.json")

    return wid


def test_save_character_auto_links_technique_and_item(link_world):
    wid = link_world
    save_studio_character(
        wid,
        "hero",
        {
            "name": "Hero",
            "base_techniques": ["test-strike"],
            "inventory": [{"id": "test-potion", "qty": 1}],
        },
    )
    cfg = load_config(wid)
    assert "test-strike" in (cfg.get("techniques") or [])
    assert "test-potion" in (cfg.get("items") or [])
