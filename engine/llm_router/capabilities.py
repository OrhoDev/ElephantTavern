"""Structured-output capability tiers per provider/model."""

from __future__ import annotations

from enum import Enum
from typing import Dict, Iterable

from engine.provider_json_schema import groq_supports_json_schema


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
    "local_openai": StructuredOutputTier.JSON_SCHEMA_STRICT,
}


def resolve_tier(provider: str, model: str) -> StructuredOutputTier:
    prov = str(provider or "").strip().lower()
    model_id = str(model or "").strip()
    try:
        from engine.local_state import acceptance

        row = acceptance()
        if (
            row.get("ready")
            and str(row.get("provider") or "").strip().lower() == prov
            and str(row.get("model") or "").strip().lower() == model_id.lower()
        ):
            mode = str(row.get("schema_mode") or "").strip().lower()
            if not mode and row.get("schema_ok"):
                mode = "json_schema"
            if mode == "json_schema":
                return StructuredOutputTier.JSON_SCHEMA_STRICT
            if mode == "json_object":
                return StructuredOutputTier.JSON_OBJECT
            # A recorded prose-only server must not look like a schema hop.
            # Otherwise the router discards a usable answer to call it.
            return StructuredOutputTier.PROMPT_ONLY
    except Exception:
        pass
    if prov == "groq" and groq_supports_json_schema(model_id):
        return StructuredOutputTier.JSON_SCHEMA_STRICT
    try:
        from engine.openai_compat_config import OPENAI_COMPAT_PROVIDERS

        if prov in OPENAI_COMPAT_PROVIDERS:
            return StructuredOutputTier.JSON_OBJECT
    except Exception:
        pass
    return CAPABILITY_TABLE.get(prov, StructuredOutputTier.PROMPT_ONLY)


def structured_output_mode(
    provider: str,
    model: str,
    *,
    schema_requested: bool,
    schema_dropped: bool = False,
) -> str:
    """Hop guarantee for diagnostics: json_schema | json_object | prompt_only.

    JSON Schema validity is not domain validity. This only reports the wire format
    the provider actually used (or fell back to).
    """
    if not schema_requested:
        return "prompt_only"
    if schema_dropped:
        return "json_object"
    prov = str(provider or "").strip().lower()
    tier = resolve_tier(provider, model)
    if tier == StructuredOutputTier.JSON_SCHEMA_STRICT:
        return "json_schema"
    if tier == StructuredOutputTier.FORCED_TOOL_CALL:
        return "json_schema"
    if tier == StructuredOutputTier.JSON_OBJECT:
        # Ollama ``format`` is the full schema when kwargs were sent.
        if prov == "ollama":
            return "json_schema"
        return "json_object"
    return "prompt_only"


def tier_supports_incremental_stream(tier: StructuredOutputTier) -> bool:
    return tier in (
        StructuredOutputTier.JSON_SCHEMA_STRICT,
        StructuredOutputTier.JSON_OBJECT,
        StructuredOutputTier.FORCED_TOOL_CALL,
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
