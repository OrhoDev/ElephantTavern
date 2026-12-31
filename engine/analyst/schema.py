"""JSON Schema kwargs for the play Analyst extractor and bulk validator.

Syntactic only. parse_analyst_extraction / validate_extraction / apply_ese_ops remain
domain authority. json_schema_strict is False: unions and free-text fields do not
survive OpenAI-style strict additionalProperties.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from engine.analyst.attributes import MAX_ATTRIBUTE_CHANGES_PER_TURN
from engine.chrono.bands import CHRONO_BAND_IDS

_WEEKDAY_ENUM = [
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
]

ANALYST_EXTRACTION_SCHEMA_NAME = "analyst_extraction"
ANALYST_VALIDATOR_SCHEMA_NAME = "analyst_validator"

EXTRACTION_CHANGES_MAX_ITEMS = MAX_ATTRIBUTE_CHANGES_PER_TURN

# Types the extractor LLM may emit. A ``cast`` row has to quote the narration that
# shows the arrival or departure; Python checks the quote and turns the row into
# spawn_entity / despawn_entity (engine/presence/arrival.py).
_CHANGE_TYPES: List[str] = [
    "attribute",
    "relation",
    "milestone",
    "complete_agenda",
    "secret_discover",
    "secret_invent",
    "lore_invalidate",
    "vitals_delta",
    "combat_state",
    "itinerary",
    "time_skip",
    "promise",
    "cast",
    "storyline",
]

SOCIAL_EXTRACTION_TYPES: List[str] = [t for t in _CHANGE_TYPES if t != "vitals_delta"]
COMBAT_EXTRACTION_TYPES: List[str] = list(_CHANGE_TYPES)

_CHANGE_FRAGMENT_BY_TYPE: Dict[str, Dict[str, Any]] = {}

_ATTRIBUTE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "attribute"},
        "entity": {"type": "string"},
        "attribute": {"type": "string"},
        # Cohere (and similar) reject empty property schemas with no ``type``.
        "old_value": {"type": ["string", "number", "boolean", "null"]},
        "new_value": {"type": ["string", "number", "boolean", "null"]},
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
        "visibility": {"type": "string"},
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

_STORYLINE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "storyline"},
        "storyline": {"type": "string"},
        "effect": {"type": "string", "enum": ["worse", "better", "settled"]},
        "evidence": {"type": "string"},
        "outcome": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "storyline", "effect", "evidence", "confidence"],
    "additionalProperties": False,
}

_SECRET_DISCOVER_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "secret_discover"},
        "entity": {"type": "string"},
        "secret_id": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["type", "entity", "secret_id", "confidence"],
    "additionalProperties": False,
}

_SECRET_INVENT_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "secret_invent"},
        "about": {"type": "string"},
        "body": {"type": "string"},
        "audiences": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
    },
    "required": ["type", "about", "body", "confidence"],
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
        "confidence": {"type": "number"},
    },
    "required": ["type", "combat_active", "confidence"],
    "additionalProperties": False,
}

_TIME_SKIP_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "time_skip"},
        "band": {"type": "string", "enum": list(CHRONO_BAND_IDS)},
        "day_delta": {"type": "integer", "minimum": 0},
        "weekday": {"type": "string", "enum": _WEEKDAY_ENUM},
        "confidence": {"type": "number"},
        "evidence": {"type": ["string", "null"]},
    },
    "required": ["type", "band", "confidence"],
    "additionalProperties": False,
}

_ITINERARY_STOP: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "label": {"type": "string"},
    },
    "required": ["label"],
    "additionalProperties": False,
}

_PROMISE_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "promise"},
        "who": {"type": "string"},
        "with": {"type": "string"},
        "what": {"type": "string"},
        "status": {"type": "string", "enum": ["open", "kept", "broken", "dropped"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "who", "with", "what", "confidence"],
    "additionalProperties": False,
}

_CAST_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "cast"},
        "entity": {"type": "string"},
        "move": {"type": "string", "enum": ["arrived", "left"]},
        "quote": {"type": "string", "description": "exact words copied from the narration"},
        "confidence": {"type": "number"},
    },
    "required": ["type", "entity", "move", "quote", "confidence"],
    "additionalProperties": False,
}

_ITINERARY_CHANGE: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "const": "itinerary"},
        "action": {"type": "string", "enum": ["set_stops", "complete_stop", "clear"]},
        "stops": {"type": "array", "items": _ITINERARY_STOP},
        "stop_id": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["type", "action", "confidence"],
    "additionalProperties": False,
}


def _register_change_fragments() -> None:
    global _CHANGE_FRAGMENT_BY_TYPE
    _CHANGE_FRAGMENT_BY_TYPE = {
        "attribute": _ATTRIBUTE_CHANGE,
        "relation": _RELATION_CHANGE,
        "milestone": _MILESTONE_CHANGE,
        "complete_agenda": _COMPLETE_AGENDA_CHANGE,
        "secret_discover": _SECRET_DISCOVER_CHANGE,
        "secret_invent": _SECRET_INVENT_CHANGE,
        "lore_invalidate": _LORE_INVALIDATE_CHANGE,
        "vitals_delta": _VITALS_DELTA_CHANGE,
        "combat_state": _COMBAT_STATE_CHANGE,
        "itinerary": _ITINERARY_CHANGE,
        "time_skip": _TIME_SKIP_CHANGE,
        "promise": _PROMISE_CHANGE,
        "cast": _CAST_CHANGE,
        "storyline": _STORYLINE_CHANGE,
    }


_register_change_fragments()


def extraction_types_for_mode(mode: str) -> List[str]:
    m = str(mode or "combat").strip().lower()
    if m == "social":
        return list(SOCIAL_EXTRACTION_TYPES)
    return list(COMBAT_EXTRACTION_TYPES)


def build_extraction_schema(
    mode: str = "combat",
    types: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Mode-split anyOf; cap_extractions still authoritative at parse time."""
    types = list(types) if types is not None else extraction_types_for_mode(mode)
    any_of = [copy.deepcopy(_CHANGE_FRAGMENT_BY_TYPE[t]) for t in types if t in _CHANGE_FRAGMENT_BY_TYPE]
    return {
        "type": "object",
        "properties": {
            "changes": {
                "type": "array",
                "maxItems": EXTRACTION_CHANGES_MAX_ITEMS,
                "items": {"anyOf": any_of},
            }
        },
        "required": ["changes"],
        "additionalProperties": False,
    }


ANALYST_EXTRACTION_SCHEMA: Dict[str, Any] = build_extraction_schema("combat")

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


def analyst_structured_kwargs(
    *,
    extraction_mode: str = "combat",
    schema: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    json_schema = schema if schema is not None else build_extraction_schema(extraction_mode)
    return {
        "json_schema": json_schema,
        "json_schema_name": ANALYST_EXTRACTION_SCHEMA_NAME,
        "json_schema_strict": False,
    }


def analyst_validator_structured_kwargs() -> Dict[str, Any]:
    return {
        "json_schema": ANALYST_VALIDATOR_SCHEMA,
        "json_schema_name": ANALYST_VALIDATOR_SCHEMA_NAME,
        "json_schema_strict": False,
    }
