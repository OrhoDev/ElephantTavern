"""Strict JSON Schema for POST /api/studio/analyst/character (Architect first call)."""

from __future__ import annotations

from typing import Any, Dict

from engine.studio.world_analyst_schema import ITEM_SUGGESTION_SCHEMA, TECHNIQUE_SUGGESTION_SCHEMA

CHARACTER_ANALYST_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "personality": {"type": "string"},
        "speaking_style": {"type": "string"},
        "background": {"type": "string"},
        "first_message": {"type": "string"},
        "example_dialogue": {"type": "string"},
        "world_fields": {
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
        "suggested_relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "predicate": {"type": "string"},
                    "object": {"type": "string"},
                },
                "required": ["predicate", "object"],
                "additionalProperties": False,
            },
        },
        "goals": {"type": "array", "items": {"type": "string"}},
        "enemies": {"type": "array", "items": {"type": "string"}},
        "suggested_techniques": {
            "type": "array",
            "items": TECHNIQUE_SUGGESTION_SCHEMA,
        },
        "suggested_items": {
            "type": "array",
            "items": ITEM_SUGGESTION_SCHEMA,
        },
    },
    "required": [
        "name",
        "personality",
        "speaking_style",
        "background",
        "first_message",
        "example_dialogue",
        "world_fields",
        "suggested_relationships",
        "goals",
        "enemies",
        "suggested_techniques",
        "suggested_items",
    ],
    "additionalProperties": False,
}

CHARACTER_ANALYST_SCHEMA_NAME = "character_analyst_response"
