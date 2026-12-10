"""Tests for Architect asset provisioning (deterministic compile, no enrich by default)."""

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

    import engine.library_io as lib_io
    import engine.library_ops as lib_ops
    import engine.studio.world_authoring as wa

    lib_dir = tmp_path / "library"
    monkeypatch.setattr(wa, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_ops, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_io, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_ops, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lib_ops, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lib_ops, "ITEMS_FILE", lib_dir / "items.json")
    monkeypatch.setattr(lib_io, "ITEMS_FILE", lib_dir / "items.json")
    lib_ops.ensure_library()
    return wid, worlds, lib_dir


def test_provision_compiles_structured_technique_without_llm(temp_world, monkeypatch):
    wid, worlds, lib_dir = temp_world
    monkeypatch.setattr(
        "engine.studio.studio_analyst.run_technique_analyst",
        lambda *_a, **_k: pytest.fail("provision must not call technique analyst by default"),
    )
    monkeypatch.setattr(
        "engine.studio.studio_analyst.run_item_analyst",
        lambda *_a, **_k: pytest.fail("provision must not call item analyst by default"),
    )

    out = provision_world_assets(
        wid,
        techniques=[{
            "name": "Ember Lance",
            "root_concept": "A short ash-rite strike.",
            "mechanism": "Channels ember-salt along a blade.",
            "output": "Piercing heat in a short line.",
            "limitation": "15 Stamina; needs ember-salt.",
            "cost": "15 Stamina",
            "requirements": "Line of sight",
            "tags": ["debuff"],
        }],
        items=[{
            "name": "Ember Salt",
            "description": "A pinch of gray salt.",
            "prompt_blurb": "A pinch of gray salt.",
            "slot": "currency",
            "effects": "Loot currency",
            "tags": ["loot"],
        }],
    )

    assert len(out["created_techniques"]) == 1
    assert len(out["created_items"]) == 1
    assert not out["errors"]

    tech = json.loads((lib_dir / "techniques.json").read_text(encoding="utf-8"))
    tid = out["created_techniques"][0]["id"]
    desc = tech[tid]["description"]
    assert "ROOT." not in desc
    assert "MECHANISM:" not in desc
    assert "ash-rite" in desc.lower()
    assert "ember-salt" in desc.lower()
    assert tech[tid]["cost"] == "15 Stamina"

    items = json.loads((lib_dir / "items.json").read_text(encoding="utf-8"))
    assert items[out["created_items"][0]["id"]]["prompt_blurb"] == "A pinch of gray salt."

    cfg = json.loads((worlds / wid / "config.json").read_text(encoding="utf-8"))
    assert tid in cfg["techniques"]
    assert cfg["mechanics"] is True
    assert world_exists(wid)


def test_provision_total_failure_leaves_mechanics_unchanged(temp_world, monkeypatch):
    wid, worlds, _lib_dir = temp_world

    def _boom(*_a, **_k):
        raise RuntimeError("row failed")

    monkeypatch.setattr("engine.library_ops.create_technique", _boom)
    monkeypatch.setattr("engine.library_ops.create_item", _boom)

    out = provision_world_assets(
        wid,
        techniques=[{"name": "Ember Lance", "description": "A strike."}],
        items=[{"name": "Ember Salt", "description": "Salt."}],
    )
    assert out["created_techniques"] == []
    assert out["created_items"] == []
    assert len(out["errors"]) == 2
    cfg = json.loads((worlds / wid / "config.json").read_text(encoding="utf-8"))
    assert cfg["mechanics"] is False


def test_provision_legacy_enrich_still_available(temp_world, monkeypatch):
    wid, _worlds, lib_dir = temp_world
    monkeypatch.setattr(
        "engine.studio.studio_analyst.run_technique_analyst",
        lambda *_a, **_k: {
            "name": "Basic Strike",
            "description": "ROOT. Simple strike.",
            "cost": "5",
            "requirements": "",
            "tags": ["offensive"],
        },
    )

    out = provision_world_assets(
        wid,
        techniques=[{"name": "Basic Strike"}],
        items=[],
        enrich=True,
    )

    assert len(out["created_techniques"]) == 1
    tech = json.loads((lib_dir / "techniques.json").read_text(encoding="utf-8"))
    assert tech[out["created_techniques"][0]["id"]]["cost"] == "5"
    assert "ROOT" not in tech[out["created_techniques"][0]["id"]]["description"]
