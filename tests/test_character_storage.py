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

    for wid in ("standalone", "ashfall_crossing"):
        wdir = worlds / wid
        wdir.mkdir()
        (wdir / "config.json").write_text("{}", encoding="utf-8")

    yield tmp_path


def test_save_and_load_library_character(isolated_storage):
    cs.save_library_character("guild_officer_kesh", {"name": "Guild Officer Kesh", "personality": "Blunt."})
    loaded = cs.load_library_character("guild_officer_kesh")
    assert loaded["name"] == "Guild Officer Kesh"
    assert (isolated_storage / "library" / "characters" / "guild_officer_kesh.json").is_file()


def test_world_stub_link_and_merge(isolated_storage):
    cs.save_library_character("guild_officer_kesh", {"name": "Guild Officer Kesh", "personality": "Blunt."})
    cs.link_world_stub("ashfall_crossing", "guild_officer_kesh")

    stub_path = isolated_storage / "worlds" / "ashfall_crossing" / "characters" / "guild_officer_kesh.json"
    assert stub_path.is_file()
    assert json.loads(stub_path.read_text(encoding="utf-8")) == {"_link": "guild_officer_kesh"}

    merged = cs.load_character("ashfall_crossing", "guild_officer_kesh")
    assert merged["name"] == "Guild Officer Kesh"
    assert merged["personality"] == "Blunt."


def test_world_override_wins_over_library(isolated_storage):
    cs.save_library_character("guild_officer_kesh", {"name": "Guild Officer Kesh", "personality": "Blunt."})
    cs.save_world_override("ashfall_crossing", "guild_officer_kesh", {"name": "Kesh (Ashfall fork)", "is_override": True, "personality": "Forked."})

    merged = cs.load_character("ashfall_crossing", "guild_officer_kesh")
    assert merged["name"] == "Kesh (Ashfall fork)"
    lib = cs.load_library_character("guild_officer_kesh")
    assert lib["name"] == "Guild Officer Kesh"


def test_migrate_monolithic_to_per_file(isolated_storage):
    lib_mega = isolated_storage / "library" / "characters.json"
    lib_mega.write_text(
        json.dumps({"mira_ashford": {"name": "Mira Ashford", "personality": "Confident."}}),
        encoding="utf-8",
    )
    world_mega = isolated_storage / "worlds" / "ashfall_crossing" / "characters.json"
    world_mega.write_text(json.dumps({"mira_ashford": {}}), encoding="utf-8")

    out = cs.migrate_monolithic_if_needed()
    assert out["status"] == "migrated"
    assert (isolated_storage / "library" / "characters" / "mira_ashford.json").is_file()
    assert (isolated_storage / "worlds" / "ashfall_crossing" / "characters" / "mira_ashford.json").is_file()
    assert not lib_mega.is_file()
    assert (lib_mega.with_suffix(".json.bak")).is_file()

    # Legacy dual-read still works until megafile is gone
    assert cs.load_library_character("mira_ashford")["name"] == "Mira Ashford"
    assert cs.character_link_mode("ashfall_crossing", "mira_ashford") == "stub"


def test_migrate_idempotent(isolated_storage):
    cs.save_library_character("x", {"name": "X"})
    first = cs.migrate_monolithic_if_needed()
    second = cs.migrate_monolithic_if_needed()
    assert first["status"] in ("migrated", "already_migrated")
    assert second["status"] == "already_migrated"


def test_world_characters_dir_rejects_path_escape(isolated_storage):
    outside = isolated_storage / "library"
    with pytest.raises(ValueError):
        cs.world_characters_dir("../../library")
    with pytest.raises(ValueError):
        cs.world_legacy_characters_path("../../library")
    assert not (outside / "characters").exists()
    assert not (outside / "config.json").exists()
    names = {p.name for p in (isolated_storage / "worlds").iterdir()}
    assert names == {"standalone", "ashfall_crossing"}


def test_world_characters_dir_accepts_hyphenated_slug(isolated_storage):
    path = cs.world_characters_dir("ash-fall")
    assert path == isolated_storage / "worlds" / "ash-fall" / "characters"
    assert path.is_dir()
