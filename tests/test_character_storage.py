"""Per-file character storage (library + world stubs/overrides)."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs


@pytest.fixture
def isolated_storage(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    lib = tmp_path / "library"
    lib.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)

    for wid in ("standalone", "jjk"):
        wdir = worlds / wid
        wdir.mkdir()
        (wdir / "config.json").write_text("{}", encoding="utf-8")

    yield tmp_path


def test_save_and_load_library_character(isolated_storage):
    cs.save_library_character("maki", {"name": "Maki Zenin", "personality": "Blunt."})
    loaded = cs.load_library_character("maki")
    assert loaded["name"] == "Maki Zenin"
    assert (isolated_storage / "library" / "characters" / "maki.json").is_file()


def test_world_stub_link_and_merge(isolated_storage):
    cs.save_library_character("maki", {"name": "Maki Zenin", "personality": "Blunt."})
    cs.link_world_stub("jjk", "maki")

    stub_path = isolated_storage / "worlds" / "jjk" / "characters" / "maki.json"
    assert stub_path.is_file()
    assert json.loads(stub_path.read_text(encoding="utf-8")) == {"_link": "maki"}

    merged = cs.load_character("jjk", "maki")
    assert merged["name"] == "Maki Zenin"
    assert merged["personality"] == "Blunt."


def test_world_override_wins_over_library(isolated_storage):
    cs.save_library_character("maki", {"name": "Maki Zenin", "personality": "Blunt."})
    cs.save_world_override("jjk", "maki", {"name": "Maki (JJK fork)", "is_override": True, "personality": "Forked."})

    merged = cs.load_character("jjk", "maki")
    assert merged["name"] == "Maki (JJK fork)"
    lib = cs.load_library_character("maki")
    assert lib["name"] == "Maki Zenin"


def test_migrate_monolithic_to_per_file(isolated_storage):
    lib_mega = isolated_storage / "library" / "characters.json"
    lib_mega.write_text(
        json.dumps({"gojo": {"name": "Gojo Satoru", "personality": "Confident."}}),
        encoding="utf-8",
    )
    world_mega = isolated_storage / "worlds" / "jjk" / "characters.json"
    world_mega.write_text(json.dumps({"gojo": {}}), encoding="utf-8")

    out = cs.migrate_monolithic_if_needed()
    assert out["status"] == "migrated"
    assert (isolated_storage / "library" / "characters" / "gojo.json").is_file()
    assert (isolated_storage / "worlds" / "jjk" / "characters" / "gojo.json").is_file()
    assert not lib_mega.is_file()
    assert (lib_mega.with_suffix(".json.bak")).is_file()

    # Legacy dual-read still works until megafile is gone
    assert cs.load_library_character("gojo")["name"] == "Gojo Satoru"
    assert cs.character_link_mode("jjk", "gojo") == "stub"


def test_migrate_idempotent(isolated_storage):
    cs.save_library_character("x", {"name": "X"})
    first = cs.migrate_monolithic_if_needed()
    second = cs.migrate_monolithic_if_needed()
    assert first["status"] in ("migrated", "already_migrated")
    assert second["status"] == "already_migrated"
