"""Character-world delta patch format (IDEAL §2)."""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.studio import library_manager
from engine.studio import world_authoring


@pytest.fixture
def isolated_patch_world(tmp_path, monkeypatch):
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

    cs.save_library_character(
        "jordan",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "appearance": "Old coat",
            "scenario": "Old opening",
            "base_techniques": ["base-tech"],
            "inventory": [{"id": "boots", "qty": 1}],
            "world_fields": {},
            "relationship_triples": [{"object": "Mira", "predicate": "wary"}],
            "state": {"relationships": {"Mira": "wary"}},
        },
    )
    yield tmp_path


def test_apply_patch_merges_world_fields_and_appends(isolated_patch_world):
    base = cs.load_library_character("jordan")
    patch = {
        "world_fields": {"band_affiliation": "Free Company"},
        "base_techniques_append": ["clinical-triage"],
        "inventory_append": [{"id": "sorel-boots", "qty": 1}],
    }
    merged = cs.apply_character_patch(base, patch)
    assert merged["world_fields"]["band_affiliation"] == "Free Company"
    assert "clinical-triage" in merged["base_techniques"]
    assert "base-tech" in merged["base_techniques"]
    ids = [x.get("id") for x in merged["inventory"] if isinstance(x, dict)]
    assert "boots" in ids and "sorel-boots" in ids


def test_save_studio_character_writes_patch_not_override(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jordan")
    library_manager.save_studio_character(
        "camp",
        "jordan",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "world_fields": {"band_affiliation": "Free Company"},
            "base_techniques": ["base-tech", "clinical-triage"],
            "inventory": [{"id": "boots", "qty": 1}, {"id": "sorel-boots", "qty": 1}],
        },
        is_override=False,
    )

    on_disk = json.loads((isolated_patch_world / "worlds" / "camp" / "characters" / "jordan.json").read_text(encoding="utf-8"))
    assert on_disk["_link"] == "jordan"
    assert on_disk["_patch"]["world_fields"]["band_affiliation"] == "Free Company"
    assert "clinical-triage" in on_disk["_patch"]["base_techniques_append"]

    lib = cs.load_library_character("jordan")
    assert lib["personality"] == "Cool."
    assert "clinical-triage" not in (lib.get("base_techniques") or [])

    loaded = library_manager.load_character("camp", "jordan")
    assert loaded["world_fields"]["band_affiliation"] == "Free Company"
    assert "clinical-triage" in loaded["base_techniques"]


def test_linked_save_can_remove_library_gear_for_this_world(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jordan")
    library_manager.save_studio_character(
        "camp",
        "jordan",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "base_techniques": [],
            "inventory": [{"id": "boots", "qty": 2}],
        },
        is_override=False,
    )

    on_disk = json.loads((isolated_patch_world / "worlds" / "camp" / "characters" / "jordan.json").read_text(encoding="utf-8"))
    assert on_disk["_patch"]["base_techniques"] == []
    assert on_disk["_patch"]["inventory"] == [{"id": "boots", "qty": 2}]
    assert "base_techniques_append" not in on_disk["_patch"]

    lib = cs.load_library_character("jordan")
    assert lib["base_techniques"] == ["base-tech"]
    assert lib["inventory"] == [{"id": "boots", "qty": 1}]

    loaded = library_manager.load_character("camp", "jordan")
    assert loaded["base_techniques"] == []
    assert loaded["inventory"] == [{"id": "boots", "qty": 2}]


def test_linked_save_writes_sheet_to_library_and_presence_to_patch(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jordan")
    library_manager.save_studio_character(
        "camp",
        "jordan",
        {
            "name": "Jordan",
            "personality": "Warmer.",
            "appearance": "Silver coat.",
            "background": "",
            "home_location": "Glade",
            "base_techniques": ["base-tech"],
            "inventory": [{"id": "boots", "qty": 1}],
        },
        is_override=False,
    )

    lib = cs.load_library_character("jordan")
    assert lib["personality"] == "Warmer."
    assert lib["appearance"] == "Silver coat."
    assert "home_location" not in lib

    on_disk = json.loads((isolated_patch_world / "worlds" / "camp" / "characters" / "jordan.json").read_text(encoding="utf-8"))
    assert on_disk["_link"] == "jordan"
    assert "personality" not in on_disk.get("_patch", {})
    assert on_disk["_patch"]["home_location"] == "Glade"

    loaded = library_manager.load_character("camp", "jordan")
    assert loaded["personality"] == "Warmer."
    assert loaded["home_location"] == "Glade"


def test_library_save_clears_blank_sheet_fields(isolated_patch_world):
    library_manager.save_studio_character(
        "standalone",
        "jordan",
        {
            "name": "Jordan",
            "personality": "",
            "appearance": "",
            "scenario": "",
            "relationship_triples": [],
        },
        is_override=False,
    )
    lib = cs.load_library_character("jordan")
    assert lib["personality"] == ""
    assert lib.get("appearance", "") == ""
    assert lib.get("scenario", "") == ""
    assert lib.get("relationship_triples") == []
    assert (lib.get("state") or {}).get("relationships") == {}


def test_library_delete_needs_resolve_then_purge(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jordan")
    out = library_manager.delete_studio_character("standalone", "jordan")
    assert out["status"] == "needs_resolve"
    assert out["links"] == [{"world_id": "camp", "char_id": "jordan"}]

    deleted = library_manager.delete_studio_character("standalone", "jordan", resolve="purge")
    assert deleted["status"] == "deleted"
    assert library_manager.character_link_mode("camp", "jordan") == "missing"
    assert cs.load_library_character("jordan") is None


def test_library_delete_decouple_freezes_merged_state(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jordan")
    library_manager.save_studio_character(
        "camp",
        "jordan",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "world_fields": {"band_affiliation": "Frozen Band"},
            "base_techniques": ["base-tech"],
            "inventory": [],
        },
        is_override=False,
    )
    library_manager.delete_studio_character("standalone", "jordan", resolve="decouple")
    mode = library_manager.character_link_mode("camp", "jordan")
    assert mode == "override"
    frozen = library_manager.load_character("camp", "jordan")
    assert frozen["world_fields"]["band_affiliation"] == "Frozen Band"
    assert cs.load_library_character("jordan") is None
