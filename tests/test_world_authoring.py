"""World authoring helpers — schema normalization and lore sections."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.studio.world_authoring import merge_world_lore_sections, normalize_character_schema


def test_normalize_character_schema_from_object():
    rows = normalize_character_schema({
        "level": "number",
        "band_affiliation": "string",
        "rating": "string",
    })
    assert len(rows) == 3
    assert rows[0]["name"] == "level"
    assert rows[0]["type"] == "number"


def test_normalize_character_schema_from_list():
    rows = normalize_character_schema([
        {"name": "curse_grade", "type": "enum", "values": ["Grade 1"]},
    ])
    assert rows[0]["name"] == "curse_grade"
    assert rows[0]["type"] == "enum"


def test_merge_world_lore_sections_writes_keyed_prose(tmp_path, monkeypatch):
    from engine import authoring

    world_id = "test_lore_world"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(authoring, "WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr(
        "engine.studio.world_authoring.WORLDS_DIR",
        tmp_path / "worlds",
    )
    monkeypatch.setattr("engine.studio.world_authoring._recompile_nce", lambda _w: None)

    merge_world_lore_sections(
        world_id,
        {
            "setting": "Mid-2000s Toronto. Slushy winters.",
            "factions": "1. Sex Bob-omb\n2. League of Evil Exes",
        },
        intro_message="Snow falls on the streets.",
    )

    data = json.loads((world_dir / "world.json").read_text(encoding="utf-8"))
    assert data["intro_message"] == "Snow falls on the streets."
    assert "Sex Bob-omb" in data["factions"]
    assert data["setting"].startswith("Mid-2000s")
