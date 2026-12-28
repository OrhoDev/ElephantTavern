"""
Provider helpers for JSON-schema / structured LLM outputs.

Callers pass ``json_schema`` (+ optional ``json_schema_name``, ``json_schema_strict``)
through ``llm_router.ask_sync`` kwargs. Each provider pops these and applies the
best supported native format.
"""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from typing import Any, Dict, Optional, Tuple

_schema_dropped: ContextVar[bool] = ContextVar("json_schema_dropped", default=False)


def reset_schema_dropped() -> None:
    _schema_dropped.set(False)


def consume_schema_dropped() -> bool:
    dropped = bool(_schema_dropped.get())
    _schema_dropped.set(False)
    return dropped


def mark_schema_dropped() -> None:
    _schema_dropped.set(True)

# Groq: only these model IDs accept response_format.type=json_schema (see Groq structured-outputs docs).
GROQ_JSON_SCHEMA_MODELS = frozenset({
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-safeguard-20b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
})


def schema_as_text(node: Any) -> str:
    """The shape of a JSON Schema in a few lines, for a model that cannot take one."""
    if not isinstance(node, dict):
        return "any"
    if "const" in node:
        return json.dumps(node["const"], ensure_ascii=False)
    options = node.get("anyOf") or node.get("oneOf")
    if isinstance(options, list):
        return "\n| ".join(schema_as_text(option) for option in options)
    enum = node.get("enum")
    if isinstance(enum, list) and 0 < len(enum) <= 40:
        return " | ".join(json.dumps(value, ensure_ascii=False) for value in enum)
    kind = node.get("type")
    if kind == "object" and isinstance(node.get("properties"), dict):
        required = set(node.get("required") or [])
        return "{" + ", ".join(
            f'"{key}"{"" if key in required else "?"}: {schema_as_text(value)}'
            for key, value in node["properties"].items()
        ) + "}"
    if kind == "array":
        inner = schema_as_text(node.get("items"))
        return f"[\n  {inner}\n]" if "\n" in inner else f"[{inner}]"
    if isinstance(kind, list):
        return " | ".join(str(part) for part in kind)
    note = str(node.get("description") or "").strip()
    return f"{kind or 'any'}{f' ({note})' if note else ''}"


def describe_schema_in_messages(params: dict, schema: Dict[str, Any]) -> None:
    """Tell a plain-JSON model the field names. Without them it makes up its own.

    The text goes on the system message, which stays the same from turn to turn.
    """
    note = (
        "The JSON must have this shape, with exactly these field names "
        f"(? marks an optional field, | separates choices):\n{schema_as_text(schema)}"
    )
    messages = list(params.get("messages") or [])
    if messages and messages[0].get("role") == "system" and isinstance(messages[0].get("content"), str):
        messages[0] = {**messages[0], "content": f"{messages[0]['content']}\n\n{note}".strip()}
    else:
        messages.insert(0, {"role": "system", "content": note})
    params["messages"] = messages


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
    params["response_format"] = openai_compatible_response_format(
        sanitize_openai_compatible_schema(schema),
        name,
        strict=strict,
    )


def strip_additional_properties(schema: Any) -> Any:
    """Deep-copy JSON Schema without ``additionalProperties`` (Gemini rejects the key)."""
    if isinstance(schema, dict):
        out: Dict[str, Any] = {}
        for key, value in schema.items():
            if key == "additionalProperties":
                continue
            out[key] = strip_additional_properties(value)
        return out
    if isinstance(schema, list):
        return [strip_additional_properties(item) for item in schema]
    return schema


_LOOKAROUND_RE = re.compile(r"\(\?[=!<]")


def strip_lookaround_patterns(schema: Any) -> Any:
    """Drop ``pattern`` values that use lookarounds (unsupported by many providers)."""
    if isinstance(schema, dict):
        out: Dict[str, Any] = {}
        for key, value in schema.items():
            if key == "pattern" and isinstance(value, str) and _LOOKAROUND_RE.search(value):
                continue
            out[key] = strip_lookaround_patterns(value)
        return out
    if isinstance(schema, list):
        return [strip_lookaround_patterns(item) for item in schema]
    return schema


_WIRE_SIZE_CONSTRAINTS = frozenset({"minLength", "maxLength", "minItems", "maxItems"})
_WIRE_NUMERIC_CONSTRAINTS = frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"})
_ANY_JSON_VALUE = {"type": ["string", "number", "boolean", "null", "object", "array"]}


def strip_wire_size_constraints(schema: Any) -> Any:
    """Drop length/item caps that Cohere rejects on json_schema.

    Python still enforces narration length and the analyst extraction cap.
    """
    if isinstance(schema, dict):
        out: Dict[str, Any] = {}
        for key, value in schema.items():
            if key in _WIRE_SIZE_CONSTRAINTS or key in _WIRE_NUMERIC_CONSTRAINTS:
                continue
            out[key] = strip_wire_size_constraints(value)
        return out
    if isinstance(schema, list):
        return [strip_wire_size_constraints(item) for item in schema]
    return schema


def strip_wire_patterns(schema: Any) -> Any:
    """Drop ``pattern`` — Cohere rejects many RE2 patterns (dialogue ids, quotes).

    Python still validates dialogue marker ids and quote-free speech text.
    """
    if isinstance(schema, dict):
        out: Dict[str, Any] = {}
        for key, value in schema.items():
            if key == "pattern":
                continue
            out[key] = strip_wire_patterns(value)
        return out
    if isinstance(schema, list):
        return [strip_wire_patterns(item) for item in schema]
    return schema


def ensure_property_types(schema: Any) -> Any:
    """Give every property schema a ``type`` (or anyOf/oneOf/$ref).

    Empty ``{}`` property nodes make Cohere return
    ``missing required field 'type'`` (e.g. analyst ``old_value``).
    """
    if isinstance(schema, dict):
        out: Dict[str, Any] = {}
        for key, value in schema.items():
            out[key] = ensure_property_types(value)
        props = out.get("properties")
        if isinstance(props, dict):
            fixed: Dict[str, Any] = {}
            for name, node in props.items():
                if not isinstance(node, dict):
                    fixed[name] = node
                    continue
                if node.get("type") or node.get("anyOf") or node.get("oneOf") or node.get("$ref"):
                    fixed[name] = node
                elif not node:
                    fixed[name] = dict(_ANY_JSON_VALUE)
                else:
                    typed = dict(node)
                    typed["type"] = list(_ANY_JSON_VALUE["type"])
                    fixed[name] = typed
            out["properties"] = fixed
        return out
    if isinstance(schema, list):
        return [ensure_property_types(item) for item in schema]
    return schema


def sanitize_openai_compatible_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Schema shape safe for Groq / Cohere / SambaNova / Cerebras json_schema mode."""
    return ensure_property_types(
        strip_wire_patterns(
            strip_wire_size_constraints(strip_lookaround_patterns(schema))
        )
    )


def coerce_gemini_json_schema(schema: Any) -> Any:
    """JSON Schema that google.genai ``types.Schema`` will accept.

    Gemini's Schema enum rejects JSON Schema unions such as
    ``{"type": ["string", "null"]}``. Convert those to a single type plus
    ``nullable: True``, and drop ``additionalProperties``.
    """
    return _coerce_gemini_node(strip_additional_properties(schema))


def _coerce_gemini_node(node: Any) -> Any:
    if isinstance(node, dict):
        out: Dict[str, Any] = {}
        for key, value in node.items():
            out[key] = _coerce_gemini_node(value)
        raw_type = out.get("type")
        if isinstance(raw_type, list):
            types = [str(item).strip().lower() for item in raw_type if item is not None]
            has_null = "null" in types
            non_null = [item for item in types if item != "null"]
            if len(non_null) == 1:
                out["type"] = non_null[0]
                if has_null:
                    out["nullable"] = True
            elif not non_null and has_null:
                out["type"] = "null"
            elif non_null:
                out["type"] = non_null[0]
                if has_null:
                    out["nullable"] = True
        return out
    if isinstance(node, list):
        return [_coerce_gemini_node(item) for item in node]
    return node


def groq_supports_json_schema(model_id: str) -> bool:
    return (model_id or "").strip().lower() in GROQ_JSON_SCHEMA_MODELS


def apply_groq_schema(
    params: dict,
    schema: Dict[str, Any],
    name: str,
    *,
    strict: bool,
    model_id: str,
) -> None:
    """Use native json_schema when the Groq model supports it; else json_object mode."""
    if groq_supports_json_schema(model_id):
        apply_openai_compatible_schema(params, schema, name, strict=strict)
    else:
        params["response_format"] = {"type": "json_object"}
        describe_schema_in_messages(params, schema)


_GROQ_SCHEMA_RETRY_MARKERS = (
    "json_schema",
    "does not match the expected schema",
    "json_validate",
    "failed_generation",
    "generated json",
    "schema validation",
)


def groq_error_is_schema_failure(text: str) -> bool:
    """True when Groq rejected json_schema mode or the generated JSON."""
    low = str(text or "").strip().lower()
    if not low:
        return False
    return any(marker in low for marker in _GROQ_SCHEMA_RETRY_MARKERS)


def groq_json_schema_retry_payload(payload: dict) -> bool:
    """Switch a failed json_schema request to json_object mode. Returns True if mutated.

    Mutates only this request payload. The process flag is cleared at the start of
    the next router hop so the downgrade does not replace that hop's json_schema.
    """
    fmt = payload.get("response_format") or {}
    if not isinstance(fmt, dict) or fmt.get("type") != "json_schema":
        return False
    updated = dict(payload)
    updated["response_format"] = {"type": "json_object"}
    schema = (fmt.get("json_schema") or {}).get("schema")
    if isinstance(schema, dict):
        describe_schema_in_messages(updated, schema)
    payload.clear()
    payload.update(updated)
    _schema_dropped.set(True)
    return True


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
