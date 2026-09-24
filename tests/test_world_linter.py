"""Studio world linter (IDEAL §6)."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.library_ops import ITEMS_FILE, TECHNIQUES_FILE
from engine.studio import library_manager
from engine.studio import world_authoring
from engine.studio.world_linter import lint_world


@pytest.fixture
def isolated_lint(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    lib = tmp_path / "library"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "techniques.json").write_text(json.dumps({"allowed": {"name": "Allowed"}}), encoding="utf-8")
    (lib / "items.json").write_text(json.dumps({"potion": {"name": "Potion"}}), encoding="utf-8")

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)
    monkeypatch.setattr(library_manager, "WORLDS_DIR", worlds)
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", worlds)
    from engine import library_io as lib_io
    from engine import library_ops as lo
    from engine.studio import world_linter as wl

    monkeypatch.setattr(lo, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lo, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(lo, "ITEMS_FILE", lib / "items.json")
    monkeypatch.setattr(lib_io, "ITEMS_FILE", lib / "items.json")
    monkeypatch.setattr(wl, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(wl, "ITEMS_FILE", lib / "items.json")

    wid = "lint_world"
    wdir = worlds / wid
    wdir.mkdir()
    (wdir / "config.json").write_text(
        json.dumps(
            {
                "world_name": wid,
                "techniques": ["allowed", "missing-tech"],
                "items": ["potion"],
                "character_schema": [{"name": "rank", "type": "text"}],
            }
        ),
        encoding="utf-8",
    )
    cs.save_library_character("hero", {"name": "Hero", "base_techniques": ["ghost-tech"], "inventory": [{"id": "ghost-item"}]})
    library_manager.link_character_to_world(wid, "hero")
    yield wid


def test_lint_flags_missing_entities(isolated_lint):
    report = lint_world(isolated_lint)
    codes = {i["code"] for i in report["issues"]}
    assert report["ok"] is False
    assert "missing_technique" in codes
    assert any(i.get("technique_id") == "missing-tech" for i in report["issues"])
    assert any(i.get("technique_id") == "ghost-tech" for i in report["issues"])
