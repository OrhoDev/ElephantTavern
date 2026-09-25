"""JSON Schema kwargs for the play Analyst extractor and bulk validator.

Syntactic only. parse_analyst_extraction / validate_extraction / apply_ese_ops remain
domain authority. json_schema_strict is False: unions and free-text fields do not
survive OpenAI-style strict additionalProperties.
"""

from __future__ import annotations

from typing import Any, Dict, List

ANALYST_EXTRACTION_SCHEMA_NAME = "analyst_extraction"
ANALYST_VALIDATOR_SCHEMA_NAME = "analyst_validator"

# Types the extractor LLM may emit. Python-authored ESE (occupancy, /spawn, clock,
# replay) still uses combat_state, spawn_entity, and time_skip via apply_ese_ops.
_CHANGE_TYPES: List[str] = [
    "attribute",
    "relation",
    "milestone",
    "complete_agenda",
    "lore_invalidate",
    "vitals_delta",
    "despawn_entity",
]

_ATTRIBUTE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "attribute"},
        "entity": {"type": "string"},
        "attribute": {"type": "string"},
        "old_value": {},
        "new_value": {},
        "confidence": {"type": "number"},
    },
    "required": ["type", "entity", "attribute", "new_value", "confidence"],
    "additionalProperties": False,
}

_RELATION_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "relation"},
        "subject": {"type": "string"},
        "predicate": {"type": "string"},
        "object": {"type": "string"},
        "strength": {"type": "number"},
        "valence": {"type": "string"},
        "confidence": {"type": "number"},
        "memo": {"type": ["string", "null"]},
    },
    "required": ["type", "subject", "predicate", "object", "confidence"],
    "additionalProperties": False,
}

_MILESTONE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "milestone"},
        "content": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["type", "content", "confidence"],
    "additionalProperties": False,
}

_COMPLETE_AGENDA_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "complete_agenda"},
        "entity": {"type": "string"},
        "agenda_key": {"type": "string"},
        "evidence": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "entity", "agenda_key", "confidence"],
    "additionalProperties": False,
}

_LORE_INVALIDATE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "lore_invalidate"},
        "mentions": {"type": "array", "items": {"type": "string"}},
        "entry_ids": {"type": "array", "items": {"type": "string"}},
        "reason": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "confidence"],
    "additionalProperties": False,
}

_VITALS_DELTA_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "vitals_delta"},
        "entity": {"type": "string"},
        "impact_severity": {"type": "string"},
        "ce_delta": {"type": "integer"},
        "condition_applied": {"type": ["string", "null"]},
        "condition_removed": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "entity", "confidence"],
    "additionalProperties": False,
}

_COMBAT_STATE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "combat_state"},
        "combat_active": {"type": "boolean"},
        "evidence": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "combat_active", "confidence"],
    "additionalProperties": False,
}

_SPAWN_ENTITY_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "spawn_entity"},
        "entity_id": {"type": "string"},
        "confidence": {"type": "number"},
        "evidence": {"type": ["string", "null"]},
    },
    "required": ["type", "entity_id", "confidence"],
    "additionalProperties": False,
}

_DESPAWN_ENTITY_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "despawn_entity"},
        "entity_id": {"type": "string"},
        "confidence": {"type": "number"},
        "evidence": {"type": ["string", "null"]},
    },
    "required": ["type", "entity_id", "confidence"],
    "additionalProperties": False,
}

_TIME_SKIP_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "time_skip"},
        "minutes_passed": {"type": "integer"},
        "confidence": {"type": "number"},
    },
    "required": ["type", "minutes_passed", "confidence"],
    "additionalProperties": False,
}

ANALYST_EXTRACTION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "changes": {
            "type": "array",
            "items": {
                "anyOf": [
                    _ATTRIBUTE_CHANGE,
                    _RELATION_CHANGE,
                    _MILESTONE_CHANGE,
                    _COMPLETE_AGENDA_CHANGE,
                    _LORE_INVALIDATE_CHANGE,
                    _VITALS_DELTA_CHANGE,
                    _DESPAWN_ENTITY_CHANGE,
                ]
            },
        }
    },
    "required": ["changes"],
    "additionalProperties": False,
}

ANALYST_VALIDATOR_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "validations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "status": {
                        "type": "string",
                        "enum": ["clean", "contradiction", "ambiguous", "error"],
                    },
                    "reason": {"type": "string"},
                },
                "required": ["id", "status", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["validations"],
    "additionalProperties": False,
}


def analyst_extraction_change_types() -> List[str]:
    return list(_CHANGE_TYPES)


def analyst_structured_kwargs() -> Dict[str, Any]:
    return {
        "json_schema": ANALYST_EXTRACTION_SCHEMA,
        "json_schema_name": ANALYST_EXTRACTION_SCHEMA_NAME,
        "json_schema_strict": False,
    }


def analyst_validator_structured_kwargs() -> Dict[str, Any]:
    return {
        "json_schema": ANALYST_VALIDATOR_SCHEMA,
        "json_schema_name": ANALYST_VALIDATOR_SCHEMA_NAME,
        "json_schema_strict": False,
    }
