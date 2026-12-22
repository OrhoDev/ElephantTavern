"""Mode-split analyst extraction JSON Schema."""

from engine.analyst.schema import (
    EXTRACTION_CHANGES_MAX_ITEMS,
    build_extraction_schema,
    extraction_types_for_mode,
)


def _anyof_consts(schema: dict) -> set[str]:
    items = schema["properties"]["changes"]["items"]["anyOf"]
    return {row["properties"]["type"]["const"] for row in items}


def test_social_schema_excludes_vitals():
    schema = build_extraction_schema("social")
    consts = _anyof_consts(schema)
    assert "vitals_delta" not in consts
    assert "itinerary" in consts
    assert "attribute" in consts
    assert "promise" in consts


def test_combat_schema_includes_vitals():
    schema = build_extraction_schema("combat")
    consts = _anyof_consts(schema)
    assert "vitals_delta" in consts


def test_changes_max_items():
    schema = build_extraction_schema("social")
    assert schema["properties"]["changes"]["maxItems"] == EXTRACTION_CHANGES_MAX_ITEMS


def test_social_and_combat_schemas_include_time_skip():
    for mode in ("social", "combat"):
        schema = build_extraction_schema(mode)
        consts = _anyof_consts(schema)
        assert "time_skip" in consts
        assert "promise" in consts


def test_time_skip_schema_includes_band_enum():
    from engine.chrono.bands import CHRONO_BAND_IDS

    schema = build_extraction_schema("social")
    items = schema["properties"]["changes"]["items"]["anyOf"]
    skip = next(r for r in items if r["properties"]["type"]["const"] == "time_skip")
    assert set(skip["properties"]["band"]["enum"]) == set(CHRONO_BAND_IDS)


def test_extraction_types_for_mode():
    assert "vitals_delta" not in extraction_types_for_mode("social")
    assert "vitals_delta" in extraction_types_for_mode("combat")
    for mode in ("social", "combat"):
        types = extraction_types_for_mode(mode)
        assert "combat_state" in types
        assert "spawn_entity" not in types
        assert "despawn_entity" not in types


def test_schema_keeps_tiny_combat_state_and_omits_cast():
    for mode in ("social", "combat"):
        consts = _anyof_consts(build_extraction_schema(mode))
        assert "combat_state" in consts
        assert "spawn_entity" not in consts
        assert "despawn_entity" not in consts
    schema = build_extraction_schema("social")
    items = schema["properties"]["changes"]["items"]["anyOf"]
    combat = next(r for r in items if r["properties"]["type"]["const"] == "combat_state")
    assert set(combat["properties"]) == {"type", "combat_active", "confidence"}
