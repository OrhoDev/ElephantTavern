"""Structured-output capability tiers per provider/model."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Iterable, Optional

from engine.structured_output import groq_supports_json_schema


class StructuredOutputTier(str, Enum):
    JSON_SCHEMA_STRICT = "json_schema_strict"
    JSON_OBJECT = "json_object"
    FORCED_TOOL_CALL = "forced_tool_call"
    PROMPT_ONLY = "prompt_only"


# Conservative defaults — extend as providers are verified.
CAPABILITY_TABLE: Dict[str, StructuredOutputTier] = {
    "openai": StructuredOutputTier.JSON_SCHEMA_STRICT,
    "groq": StructuredOutputTier.JSON_OBJECT,
    "gemini": StructuredOutputTier.JSON_SCHEMA_STRICT,
    "anthropic": StructuredOutputTier.FORCED_TOOL_CALL,
    "ollama": StructuredOutputTier.JSON_OBJECT,
}


def resolve_tier(provider: str, model: str) -> StructuredOutputTier:
    prov = str(provider or "").strip().lower()
    model_id = str(model or "").strip()
    if prov == "groq" and groq_supports_json_schema(model_id):
        return StructuredOutputTier.JSON_SCHEMA_STRICT
    return CAPABILITY_TABLE.get(prov, StructuredOutputTier.PROMPT_ONLY)


def tier_supports_incremental_stream(tier: StructuredOutputTier) -> bool:
    return tier in (
        StructuredOutputTier.JSON_SCHEMA_STRICT,
        StructuredOutputTier.JSON_OBJECT,
    )


# Weakest first, so a chain's guarantee is the minimum over its reachable providers.
_TIER_STRENGTH = {
    StructuredOutputTier.PROMPT_ONLY: 0,
    StructuredOutputTier.FORCED_TOOL_CALL: 1,
    StructuredOutputTier.JSON_OBJECT: 2,
    StructuredOutputTier.JSON_SCHEMA_STRICT: 3,
}


def weakest_tier(tiers: Iterable[StructuredOutputTier]) -> StructuredOutputTier:
    """
    Reduce candidate provider tiers to the guarantee the caller can actually rely on.

    A streaming call may fall through to any provider still in the chain, so promising
    incremental JSON because the primary supports it is unsound.
    """
    found = list(tiers)
    if not found:
        return StructuredOutputTier.PROMPT_ONLY
    return min(found, key=lambda t: _TIER_STRENGTH.get(t, 0))


def response_format_for_tier(
    tier: StructuredOutputTier,
    schema: Dict[str, Any],
    *,
    schema_name: str = "narration_spliced",
    strict: bool = True,
) -> Optional[Dict[str, Any]]:
    if tier == StructuredOutputTier.JSON_SCHEMA_STRICT:
        return {
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "strict": strict,
                "schema": schema,
            },
        }
    if tier == StructuredOutputTier.JSON_OBJECT:
        return {"type": "json_object"}
    return None
