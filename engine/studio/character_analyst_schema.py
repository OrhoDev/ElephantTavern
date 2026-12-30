"""Strict JSON Schema for POST /api/studio/analyst/character (Architect first call)."""

from __future__ import annotations

from typing import Any, Dict

CHARACTER_ANALYST_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "pronouns": {"type": "string"},
        "appearance": {"type": "string"},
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
    },
    "required": [
        "name",
        "appearance",
        "personality",
        "speaking_style",
        "background",
        "first_message",
        "example_dialogue",
        "world_fields",
        "suggested_relationships",
    ],
    "additionalProperties": False,
}

CHARACTER_ANALYST_SCHEMA_NAME = "character_analyst_response"
