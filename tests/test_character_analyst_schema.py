"""Character Architect structured output schema."""

from engine.studio.character_analyst_schema import CHARACTER_ANALYST_RESPONSE_SCHEMA
from engine.studio.world_analyst_schema import TECHNIQUE_SUGGESTION_SCHEMA


def test_character_schema_includes_structured_techniques():
    props = CHARACTER_ANALYST_RESPONSE_SCHEMA["properties"]
    assert "suggested_techniques" in props
    assert props["suggested_techniques"]["items"] == TECHNIQUE_SUGGESTION_SCHEMA
    assert "root_concept" in TECHNIQUE_SUGGESTION_SCHEMA["required"]
