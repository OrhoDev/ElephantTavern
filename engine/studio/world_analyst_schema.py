"""Strict JSON Schema for POST /api/studio/analyst/world (Architect first call)."""

from __future__ import annotations

from typing import Any, Dict

# Shared sub-schemas ---------------------------------------------------------

TECHNIQUE_SUGGESTION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "root_concept": {"type": "string"},
        "mechanism": {"type": "string"},
        "output": {"type": "string"},
        "limitation": {"type": "string"},
        "cost": {"type": "string"},
        "requirements": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "name",
        "root_concept",
        "mechanism",
        "output",
        "limitation",
        "cost",
        "requirements",
    ],
    "additionalProperties": False,
}

ITEM_SUGGESTION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "slot": {"type": "string"},
        "prompt_blurb": {
            "type": "string",
            "description": "One clear sentence under 15 words describing what the item is and does.",
        },
        "description": {"type": "string"},
        "effects": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "stackable": {"type": "boolean"},
        "default_qty": {"type": "integer"},
    },
    "required": ["name", "slot", "prompt_blurb", "description", "effects"],
    "additionalProperties": False,
}

WORLD_ANALYST_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "world_draft": {
            "type": "object",
            "properties": {
                "suggested_world_name": {"type": "string"},
                "intro_message": {"type": "string"},
                "system_directive": {"type": "string"},
                "narrator_style": {"type": "string"},
                "forbidden_words": {"type": "array", "items": {"type": "string"}},
                "terminology": {
                    "type": "object",
                    "properties": {
                        "magic_system": {"type": "string"},
                        "ultimate_move": {"type": "string"},
                        "energy": {"type": "string"},
                    },
                    "required": ["magic_system", "ultimate_move", "energy"],
                    "additionalProperties": False,
                },
                "mechanics": {"type": "boolean"},
                "lore": {"type": "boolean"},
                "system_math": {
                    "type": "object",
                    "properties": {
                        "health_stat": {"type": "string"},
                        "energy_stat": {"type": "string"},
                        "base_max_health": {"type": "integer"},
                        "base_max_energy": {"type": "integer"},
                        "ability_tiers": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "triggers": {"type": "array", "items": {"type": "string"}},
                                    "cost": {"type": "number"},
                                    "cooldown": {"type": "integer"},
                                },
                                "required": ["name", "triggers", "cost", "cooldown"],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": [
                        "health_stat",
                        "energy_stat",
                        "base_max_health",
                        "base_max_energy",
                        "ability_tiers",
                    ],
                    "additionalProperties": False,
                },
            },
            "required": [
                "suggested_world_name",
                "intro_message",
                "system_directive",
                "narrator_style",
                "forbidden_words",
                "terminology",
                "mechanics",
                "lore",
                "system_math",
            ],
            "additionalProperties": False,
        },
        "lore_sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["key", "text"],
                "additionalProperties": False,
            },
        },
        "suggested_schema_fields": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "type": {"type": "string"},
                    "values": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "type", "values"],
                "additionalProperties": False,
            },
        },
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
        "world_draft",
        "lore_sections",
        "suggested_schema_fields",
        "suggested_techniques",
        "suggested_items",
    ],
    "additionalProperties": False,
}

WORLD_ANALYST_SCHEMA_NAME = "world_analyst_response"
