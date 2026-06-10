"""World lore section merge and schema normalization."""

import json
from pathlib import Path

from engine.studio.world_authoring import merge_world_lore_sections, normalize_character_schema


def test_normalize_character_schema_object():
    rows = normalize_character_schema({
        "level": "number",
        "band_affiliation": "string",
    })
    assert len(rows) == 2
    assert rows[0]["name"] == "level"
    assert rows[0]["type"] == "number"


def test_merge_world_lore_sections_writes_top_level_keys(tmp_path, monkeypatch):
    import engine.studio.world_authoring as wa

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path)
    wid = "demo"
    (tmp_path / wid).mkdir()
    (tmp_path / wid / "config.json").write_text("{}", encoding="utf-8")

    merge_world_lore_sections(
        wid,
        {
            "setting": "Toronto in winter.",
            "factions": "1. Sex Bob-omb\n2. Evil Exes",
        },
        intro_message="Snow falls.",
    )

    data = json.loads((tmp_path / wid / "world.json").read_text(encoding="utf-8"))
    assert data["intro_message"] == "Snow falls."
    assert data["setting"] == "Toronto in winter."
    assert "factions" in data
    assert "sections" not in data
