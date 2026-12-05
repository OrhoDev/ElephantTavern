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
        "jack",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "base_techniques": ["base-tech"],
            "inventory": [{"id": "boots", "qty": 1}],
            "world_fields": {},
        },
    )
    yield tmp_path


def test_apply_patch_merges_world_fields_and_appends(isolated_patch_world):
    base = cs.load_library_character("jack")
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
    library_manager.link_character_to_world("camp", "jack")
    library_manager.save_studio_character(
        "camp",
        "jack",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "world_fields": {"band_affiliation": "Free Company"},
            "base_techniques": ["base-tech", "clinical-triage"],
            "inventory": [{"id": "boots", "qty": 1}, {"id": "sorel-boots", "qty": 1}],
        },
        is_override=False,
    )

    on_disk = json.loads((isolated_patch_world / "worlds" / "camp" / "characters" / "jack.json").read_text(encoding="utf-8"))
    assert on_disk["_link"] == "jack"
    assert on_disk["_patch"]["world_fields"]["band_affiliation"] == "Free Company"
    assert "clinical-triage" in on_disk["_patch"]["base_techniques_append"]

    lib = cs.load_library_character("jack")
    assert lib["personality"] == "Cool."
    assert "clinical-triage" not in (lib.get("base_techniques") or [])

    loaded = library_manager.load_character("camp", "jack")
    assert loaded["world_fields"]["band_affiliation"] == "Free Company"
    assert "clinical-triage" in loaded["base_techniques"]


def test_library_delete_needs_resolve_then_purge(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jack")
    out = library_manager.delete_studio_character("standalone", "jack")
    assert out["status"] == "needs_resolve"
    assert out["links"] == [{"world_id": "camp", "char_id": "jack"}]

    deleted = library_manager.delete_studio_character("standalone", "jack", resolve="purge")
    assert deleted["status"] == "deleted"
    assert library_manager.character_link_mode("camp", "jack") == "missing"
    assert cs.load_library_character("jack") is None


def test_library_delete_decouple_freezes_merged_state(isolated_patch_world):
    library_manager.link_character_to_world("camp", "jack")
    library_manager.save_studio_character(
        "camp",
        "jack",
        {
            "name": "Jordan",
            "personality": "Cool.",
            "world_fields": {"band_affiliation": "Frozen Band"},
            "base_techniques": ["base-tech"],
            "inventory": [],
        },
        is_override=False,
    )
    library_manager.delete_studio_character("standalone", "jack", resolve="decouple")
    mode = library_manager.character_link_mode("camp", "jack")
    assert mode == "override"
    frozen = library_manager.load_character("camp", "jack")
    assert frozen["world_fields"]["band_affiliation"] == "Frozen Band"
    assert cs.load_library_character("jack") is None
