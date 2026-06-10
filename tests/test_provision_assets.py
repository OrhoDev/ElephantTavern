"""Tests for Architect asset provisioning."""

import json
from pathlib import Path

import pytest

from engine.studio.world_authoring import provision_world_assets, world_exists


@pytest.fixture
def temp_world(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    wid = "test_world"
    wdir = worlds / wid
    wdir.mkdir(parents=True)
    (wdir / "config.json").write_text(
        json.dumps({"world_name": "Test", "mechanics": False, "lore": True, "techniques": [], "items": []}),
        encoding="utf-8",
    )
    (wdir / "world.json").write_text('{"setting": "Test."}', encoding="utf-8")
    (wdir / "techniques.json").write_text("{}", encoding="utf-8")
    (wdir / "items.json").write_text("{}", encoding="utf-8")

    import engine.library_ops as lib_ops
    import engine.studio.world_authoring as wa

    lib_dir = tmp_path / "library"
    monkeypatch.setattr(wa, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_ops, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_ops, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lib_ops, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lib_ops, "ITEMS_FILE", lib_dir / "items.json")
    lib_ops.ensure_library()
    return wid, worlds, lib_dir


def test_provision_world_assets_creates_and_links(temp_world, monkeypatch):
    wid, worlds, lib_dir = temp_world

    monkeypatch.setattr(
        "engine.studio_analyst.run_technique_analyst",
        lambda *_a, **_k: {
            "name": "The Glow",
            "description": "ROOT. Locks target in apathy.",
            "cost": "40 Willpower",
            "requirements": "Line of sight",
            "tags": ["debuff"],
        },
    )
    monkeypatch.setattr(
        "engine.studio_analyst.run_item_analyst",
        lambda *_a, **_k: {
            "name": "Canadian Coin",
            "description": "Dropped after defeats.",
            "prompt_blurb": "A cold Canadian coin.",
            "slot": "currency",
            "effects": "Loot",
            "tags": ["loot"],
        },
    )

    out = provision_world_assets(
        wid,
        techniques=[{"name": "The Glow", "description": "Locks target in apathy."}],
        items=[{"name": "Canadian Coin", "description": "Dropped after defeats."}],
        enrich=True,
    )

    assert len(out["created_techniques"]) == 1
    assert len(out["created_items"]) == 1
    assert not out["errors"]

    tech = json.loads((lib_dir / "techniques.json").read_text(encoding="utf-8"))
    items = json.loads((lib_dir / "items.json").read_text(encoding="utf-8"))
    assert out["created_techniques"][0]["id"] in tech
    assert out["created_items"][0]["id"] in items
    assert "ROOT." in tech[out["created_techniques"][0]["id"]]["description"]

    cfg = json.loads((worlds / wid / "config.json").read_text(encoding="utf-8"))
    assert out["created_techniques"][0]["id"] in cfg["techniques"]
    assert out["created_items"][0]["id"] in cfg["items"]
    assert cfg["mechanics"] is True
    assert world_exists(wid)


def test_provision_world_assets_without_enrich(temp_world, monkeypatch):
    wid, _worlds, lib_dir = temp_world
    monkeypatch.setattr(
        "engine.studio_analyst.run_technique_analyst",
        lambda *_a, **_k: pytest.fail("should not enrich"),
    )

    out = provision_world_assets(
        wid,
        techniques=[{
            "name": "Basic Strike",
            "description": "ROOT. Simple strike. MECHANISM: Punch. OUTPUT: Damage. LIMITATION: None.",
            "cost": "5",
            "requirements": "",
            "tags": ["offensive"],
        }],
        items=[],
        enrich=False,
    )

    assert len(out["created_techniques"]) == 1
    tech = json.loads((lib_dir / "techniques.json").read_text(encoding="utf-8"))
    assert tech[out["created_techniques"][0]["id"]]["cost"] == "5"
