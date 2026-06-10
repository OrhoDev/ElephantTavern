from engine.studio_analyst import PRESET_LORE_SECTION_KEYS, _coerce_lore_sections


def test_coerce_lore_sections_from_keyed_list():
    parsed = {
        "lore_sections": [
            {"key": "setting", "text": "Toronto indie scene."},
            {"key": "factions", "text": "The League of Evil Exes."},
        ],
    }
    rows = _coerce_lore_sections(parsed)
    assert [r["key"] for r in rows] == ["setting", "factions"]
    assert "Toronto" in rows[0]["text"]


def test_coerce_lore_sections_from_dict():
    parsed = {
        "lore_sections": {
            "physics": "Combat uses XP and guts.",
            "locations": "Mapleview Mall.",
        },
    }
    rows = _coerce_lore_sections(parsed)
    assert {r["key"] for r in rows} == {"physics", "locations"}


def test_coerce_lore_chunks_fallback_to_preset_keys():
    parsed = {
        "lore_chunks": [
            "World overview paragraph.",
            "Rules of magic paragraph.",
            "Groups and politics.",
        ],
    }
    rows = _coerce_lore_sections(parsed)
    assert rows[0]["key"] == PRESET_LORE_SECTION_KEYS[0]
    assert rows[1]["key"] == PRESET_LORE_SECTION_KEYS[1]
    assert rows[2]["key"] == PRESET_LORE_SECTION_KEYS[2]


def test_coerce_normalizes_section_keys():
    parsed = {
        "lore_sections": [{"key": "Items And Inventory", "text": "Gear list."}],
    }
    rows = _coerce_lore_sections(parsed)
    assert rows[0]["key"] == "items_and_inventory"


def test_coerce_merges_disallowed_lore_keys_into_physics():
    parsed = {
        "lore_sections": [
            {"key": "physics", "text": "Combat uses coins."},
            {"key": "subspace", "text": "Fast-travel dimension."},
            {"key": "the_glow", "text": "Psychological trap."},
        ],
    }
    rows = _coerce_lore_sections(parsed)
    keys = {r["key"] for r in rows}
    assert "subspace" not in keys
    assert "the_glow" not in keys
    assert "physics" in keys
    assert "Fast-travel" in rows[0]["text"]
    assert "Psychological" in rows[0]["text"]
