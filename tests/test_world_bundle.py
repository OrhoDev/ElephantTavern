"""World .etw export/import (IDEAL §4)."""

from __future__ import annotations

import json
import shutil
import zipfile

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.library_ops import ITEMS_FILE, LIBRARY_DIR, TECHNIQUES_FILE
from engine.studio import library_manager
from engine.studio import world_authoring
from engine.studio import world_bundle as wb
from engine.studio.world_bundle import export_world_bundle, import_world_bundle


@pytest.fixture
def isolated_bundle(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    lib = tmp_path / "library"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "techniques.json").write_text(json.dumps({"flame": {"name": "Flame", "description": "Fire."}}), encoding="utf-8")
    (lib / "items.json").write_text(json.dumps({"potion": {"name": "Potion", "description": "Heal."}}), encoding="utf-8")

    for mod in (authoring_mod, cs, library_manager, world_authoring, wb):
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
    monkeypatch.setattr(wb, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(wb, "ITEMS_FILE", lib / "items.json")

    wid = "export_me"
    wdir = worlds / wid
    wdir.mkdir()
    (wdir / "config.json").write_text(
        json.dumps({"world_name": "Export Me", "techniques": ["flame"], "items": ["potion"]}),
        encoding="utf-8",
    )
    (wdir / "world.json").write_text(json.dumps({"setting": "A test world."}), encoding="utf-8")
    cs.save_library_character("npc", {"name": "NPC", "personality": "Friendly."})
    library_manager.link_character_to_world(wid, "npc")
    yield tmp_path


def test_export_bundle_structure(isolated_bundle):
    bundle_path = isolated_bundle / "test.etw"
    export_world_bundle("export_me", bundle_path)
    assert bundle_path.is_file()

    with zipfile.ZipFile(bundle_path, "r") as zf:
        names = zf.namelist()
        assert "manifest.json" in names
        assert any(n.startswith("world/") for n in names)
        assert "dependencies/techniques.json" in names
        deps = json.loads(zf.read("dependencies/techniques.json"))
        assert "flame" in deps


def test_import_bundle_merges_dependencies(isolated_bundle):
    bundle_path = isolated_bundle / "roundtrip.etw"
    export_world_bundle("export_me", bundle_path)

    shutil.rmtree(isolated_bundle / "worlds" / "export_me")
    (isolated_bundle / "library" / "techniques.json").write_text("{}", encoding="utf-8")
    (isolated_bundle / "library" / "items.json").write_text("{}", encoding="utf-8")

    out = import_world_bundle(bundle_path, target_world_id="imported_world")
    assert out["status"] == "imported"
    assert out["world_id"] == "imported_world"
    assert (isolated_bundle / "worlds" / "imported_world" / "config.json").is_file()
    tech = json.loads((isolated_bundle / "library" / "techniques.json").read_text(encoding="utf-8"))
    assert "flame" in tech
