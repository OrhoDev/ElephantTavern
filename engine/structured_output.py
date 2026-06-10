"""
Provider helpers for JSON-schema / structured LLM outputs.

Callers pass ``json_schema`` (+ optional ``json_schema_name``, ``json_schema_strict``)
through ``llm_router.ask_sync`` kwargs. Each provider pops these and applies the
best supported native format.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, Tuple


def pop_json_schema_kwargs(kwargs: dict) -> Tuple[Optional[Dict[str, Any]], str, bool]:
    schema = kwargs.pop("json_schema", None)
    name = str(kwargs.pop("json_schema_name", None) or "response").strip() or "response"
    strict = bool(kwargs.pop("json_schema_strict", True))
    if not isinstance(schema, dict) or not schema:
        return None, name, strict
    return schema, name, strict


def openai_compatible_response_format(
    schema: Dict[str, Any],
    name: str,
    *,
    strict: bool = True,
) -> Dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": strict,
            "schema": schema,
        },
    }


def apply_openai_compatible_schema(params: dict, schema: Dict[str, Any], name: str, *, strict: bool) -> None:
    params["response_format"] = openai_compatible_response_format(schema, name, strict=strict)


def extract_anthropic_tool_json(response) -> str:
    """Return JSON text from a forced single-tool response."""
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", None) == "tool_use":
            inp = getattr(block, "input", None)
            if isinstance(inp, dict):
                return json.dumps(inp, ensure_ascii=False)
            if inp is not None:
                return str(inp)
    return ""


def ollama_format_payload(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Ollama ``/api/generate`` accepts a JSON Schema object as ``format``."""
    return dict(schema)
