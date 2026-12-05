"""Dynamic per-turn enums on analyst extraction JSON Schema."""

from engine.analyst.schema import build_extraction_schema
from engine.analyst.schema_context import AnalystSchemaContext, build_dynamic_extraction_schema


def _attribute_arm(schema: dict) -> dict:
    for row in schema["properties"]["changes"]["items"]["anyOf"]:
        if row["properties"]["type"]["const"] == "attribute":
            return row
    raise AssertionError("no attribute arm")


def test_dynamic_schema_entity_and_attribute_enums():
    ctx = AnalystSchemaContext(
        db_state={"Ren Carver": {"status.mood": "guarded", "inventory.sword": True}},
        scene_roster=["Ren Carver"],
        witnesses=["Ren Carver", "Jordan"],
    )
    schema = build_dynamic_extraction_schema(ctx, "social")
    arm = _attribute_arm(schema)
    assert arm["properties"]["entity"].get("enum") == ["Ren Carver"]
    attr_enum = arm["properties"]["attribute"].get("enum") or []
    assert "status.mood" not in attr_enum
    assert "inventory.sword" in attr_enum


def test_empty_roster_falls_back_to_string_entity():
    ctx = AnalystSchemaContext(db_state={}, scene_roster=[])
    schema = build_dynamic_extraction_schema(ctx, "social")
    arm = _attribute_arm(schema)
    assert arm["properties"]["entity"] == {"type": "string"}


def test_social_dynamic_still_omits_vitals():
    ctx = AnalystSchemaContext(scene_roster=["A"])
    schema = build_dynamic_extraction_schema(ctx, "social")
    consts = {r["properties"]["type"]["const"] for r in schema["properties"]["changes"]["items"]["anyOf"]}
    assert "vitals_delta" not in consts


def test_enum_cap_overflow_uses_plain_string():
    many = {f"entity_{i}": {"status.mood": "calm"} for i in range(130)}
    ctx = AnalystSchemaContext(db_state=many, scene_roster=list(many.keys()))
    schema = build_dynamic_extraction_schema(ctx, "social")
    arm = _attribute_arm(schema)
    assert arm["properties"]["entity"] == {"type": "string"}


def test_static_mode_schema_unchanged_without_context():
    base = build_extraction_schema("combat")
    assert "maxItems" in base["properties"]["changes"]
