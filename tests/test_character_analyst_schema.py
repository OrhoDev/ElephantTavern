"""Character Architect structured output schema."""

from engine.studio.character_analyst_schema import CHARACTER_ANALYST_RESPONSE_SCHEMA


def test_character_schema_covers_identity_fields_only():
    props = CHARACTER_ANALYST_RESPONSE_SCHEMA["properties"]
    assert "appearance" in props
    assert "suggested_relationships" in props
    assert "suggested_techniques" not in props
    assert "suggested_items" not in props
    assert "goals" not in props
