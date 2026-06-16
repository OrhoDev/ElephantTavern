"""World Studio settings and lore section helpers."""

from engine.studio.world_authoring import merge_world_lore_sections, normalize_character_schema


def test_normalize_character_schema_object_map():
    rows = normalize_character_schema({
        "level": "number",
        "band_affiliation": "string",
        "rating": "string",
    })
    assert len(rows) == 3
    assert rows[0]["name"] == "level"
    assert rows[0]["type"] == "number"


def test_normalize_character_schema_list_passthrough():
    raw = [{"name": "curse_grade", "type": "enum", "values": ["Grade 1"]}]
    assert normalize_character_schema(raw) == raw


def test_merge_world_lore_sections_writes_plain_prose(tmp_path, monkeypatch):
    from engine.studio import world_authoring as wa

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path)
    (tmp_path / "demo").mkdir()
    merge_world_lore_sections(
        "demo",
        {
            "factions": "1. Sex Bob-omb - indie band.\n2. League of Evil Exes - syndicate.",
            "setting": "Mid-2000s Toronto.",
        },
        intro_message="Snow falls on slushy streets.",
    )
    import json

    data = json.loads((tmp_path / "demo" / "world.json").read_text(encoding="utf-8"))
    assert data["intro_message"].startswith("Snow falls")
    assert "Sex Bob-omb" in data["factions"]
    assert data["setting"] == "Mid-2000s Toronto."
