"""Structured JSON schema routing for Architect / llm_router."""

from __future__ import annotations

import json

import pytest

from engine.provider_json_schema import (
    apply_groq_schema,
    coerce_gemini_json_schema,
    groq_supports_json_schema,
    openai_compatible_response_format,
    pop_json_schema_kwargs,
    strip_additional_properties,
)
from engine.studio.world_analyst_schema import (
    ITEM_SUGGESTION_SCHEMA,
    TECHNIQUE_SUGGESTION_SCHEMA,
    WORLD_ANALYST_RESPONSE_SCHEMA,
)


def test_world_analyst_schema_requires_technique_description():
    tech = TECHNIQUE_SUGGESTION_SCHEMA
    assert "description" in tech["properties"]
    assert "description" in tech["required"]
    assert "name" in tech["required"]
    assert "root_concept" in tech["required"]
    assert "mechanism" in tech["required"]
    assert "output" in tech["required"]
    assert "limitation" in tech["required"]


def test_world_analyst_schema_requires_item_fields():
    item = ITEM_SUGGESTION_SCHEMA
    assert "prompt_blurb" in item["required"]
    assert "slot" in item["required"]


def test_world_analyst_top_level_shape():
    assert WORLD_ANALYST_RESPONSE_SCHEMA["type"] == "object"
    assert "suggested_techniques" in WORLD_ANALYST_RESPONSE_SCHEMA["properties"]
    assert "suggested_items" in WORLD_ANALYST_RESPONSE_SCHEMA["properties"]


def test_pop_json_schema_kwargs():
    kw = {
        "json_schema": {"type": "object"},
        "json_schema_name": "world_pkg",
        "json_schema_strict": False,
        "temperature": 0.2,
    }
    schema, name, strict = pop_json_schema_kwargs(kw)
    assert schema == {"type": "object"}
    assert name == "world_pkg"
    assert strict is False
    assert "json_schema" not in kw


def test_strip_additional_properties_removes_nested_keys():
    raw = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "x": {"type": "string", "additionalProperties": {"type": "string"}},
        },
    }
    cleaned = strip_additional_properties(raw)
    assert "additionalProperties" not in cleaned
    assert "additionalProperties" not in cleaned["properties"]["x"]


def test_sanitize_openai_compatible_schema_drops_lookaround_patterns():
    from engine.provider_json_schema import sanitize_openai_compatible_schema

    raw = {
        "type": "object",
        "properties": {
            "ok": {"type": "string", "pattern": r"^[A-Z]+$"},
            "bad": {"type": "string", "pattern": r"^(?!x).+"},
        },
    }
    cleaned = sanitize_openai_compatible_schema(raw)
    # Cohere rejects many patterns (including simple ones on dialogue ids); strip all.
    assert "pattern" not in cleaned["properties"]["ok"]
    assert "pattern" not in cleaned["properties"]["bad"]


def test_sanitize_openai_compatible_schema_strips_length_and_item_caps():
    from engine.provider_json_schema import sanitize_openai_compatible_schema

    raw = {
        "type": "object",
        "properties": {
            "narration": {"type": "string", "minLength": 40, "maxLength": 800},
            "changes": {"type": "array", "maxItems": 12, "minItems": 0},
        },
    }
    cleaned = sanitize_openai_compatible_schema(raw)
    narration = cleaned["properties"]["narration"]
    changes = cleaned["properties"]["changes"]
    assert "minLength" not in narration and "maxLength" not in narration
    assert "maxItems" not in changes and "minItems" not in changes
    assert narration["type"] == "string"


def test_sanitize_openai_compatible_schema_types_empty_properties_and_strips_patterns():
    from engine.analyst.schema import _ATTRIBUTE_CHANGE
    from engine.narration_panels.schemas import build_narration_schema
    from engine.provider_json_schema import sanitize_openai_compatible_schema

    attr = sanitize_openai_compatible_schema(_ATTRIBUTE_CHANGE)
    assert attr["properties"]["old_value"].get("type")
    assert attr["properties"]["new_value"].get("type")

    empty = sanitize_openai_compatible_schema(
        {"type": "object", "properties": {"old_value": {}, "flag": {"description": "x"}}}
    )
    assert empty["properties"]["old_value"]["type"]
    assert empty["properties"]["flag"]["type"]

    narr = sanitize_openai_compatible_schema(
        build_narration_schema([{"name": "Ren Carver"}], context={"scene": "Apartment"})
    )
    dialogue_id = narr["properties"]["dialogue"]["items"]["properties"]["id"]
    dialogue_text = narr["properties"]["dialogue"]["items"]["properties"]["text"]
    assert "pattern" not in dialogue_id
    assert "pattern" not in dialogue_text
    assert dialogue_id["type"] == "string"


def _schema_types(node, acc=None):
    acc = [] if acc is None else acc
    if isinstance(node, dict):
        if "type" in node:
            acc.append(node["type"])
        for value in node.values():
            _schema_types(value, acc)
    elif isinstance(node, list):
        for item in node:
            _schema_types(item, acc)
    return acc


def test_coerce_gemini_json_schema_flattens_null_unions():
    raw = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "memo": {"type": ["string", "null"]},
            "reason": {"type": ["null", "string"]},
        },
    }
    cleaned = coerce_gemini_json_schema(raw)
    assert "additionalProperties" not in cleaned
    assert cleaned["properties"]["memo"] == {"type": "string", "nullable": True}
    assert cleaned["properties"]["reason"]["type"] == "string"
    assert cleaned["properties"]["reason"]["nullable"] is True
    assert not any(isinstance(t, list) for t in _schema_types(cleaned))


def test_analyst_schema_gemini_has_no_list_types():
    from engine.analyst.schema import ANALYST_EXTRACTION_SCHEMA

    cleaned = coerce_gemini_json_schema(ANALYST_EXTRACTION_SCHEMA)
    assert not any(isinstance(t, list) for t in _schema_types(cleaned))
    memo = cleaned["properties"]["changes"]["items"]["anyOf"][1]["properties"]["memo"]
    assert memo["type"] == "string"
    assert memo["nullable"] is True


def test_groq_schema_fallback_for_llama():
    payload: dict = {}
    apply_groq_schema(
        payload,
        {"type": "object"},
        "world_pkg",
        strict=False,
        model_id="llama-3.3-70b-versatile",
    )
    assert payload["response_format"] == {"type": "json_object"}
    assert not groq_supports_json_schema("llama-3.3-70b-versatile")


def test_groq_schema_native_for_gpt_oss():
    payload: dict = {}
    apply_groq_schema(
        payload,
        {"type": "object"},
        "world_pkg",
        strict=False,
        model_id="openai/gpt-oss-20b",
    )
    assert payload["response_format"]["type"] == "json_schema"
    assert groq_supports_json_schema("openai/gpt-oss-20b")


def test_openai_compatible_response_format_strict():
    fmt = openai_compatible_response_format({"type": "object"}, "test_schema", strict=True)
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["name"] == "test_schema"


def test_run_character_analyst_passes_json_schema(monkeypatch):
    from engine.studio.studio_analyst import run_character_analyst

    captured = {}

    def fake_ask(*_a, **kw):
        captured.update(kw)
        return json.dumps({
            "name": "Mira",
            "appearance": "Tall guard in gray cloak.",
            "personality": "Calm",
            "speaking_style": "Direct",
            "background": "A guard.",
            "first_message": "Hello.",
            "example_dialogue": "",
            "world_fields": {},
            "suggested_relationships": [],
        })

    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")

    run_character_analyst("Mira is a guard.", None, schema_fields=[])
    assert captured.get("json_schema_name") == "character_analyst_response"
    assert captured.get("json_schema_strict") is False
    assert "appearance" in captured["json_schema"]["properties"]
    assert "suggested_techniques" not in captured["json_schema"]["properties"]


def test_run_world_analyst_passes_json_schema(monkeypatch):
    from engine.studio.studio_analyst import run_world_analyst

    captured = {}

    def fake_ask(*_a, **kw):
        captured.update(kw)
        return '{"world_draft":{"suggested_world_name":"X","intro_message":"","system_directive":"","narrator_style":"","forbidden_words":[],"terminology":{"magic_system":"","ultimate_move":"","energy":""},"mechanics":true,"lore":true,"system_math":{"health_stat":"HP","energy_stat":"Energy","base_max_health":100,"base_max_energy":100,"ability_tiers":[]}},"lore_sections":[],"suggested_schema_fields":[],"suggested_techniques":[],"suggested_items":[]}'

    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")

    run_world_analyst("test prose", "w1")
    assert "json_schema" in captured
    assert captured["json_schema_name"] == "world_analyst_response"
    assert "suggested_techniques" in captured["json_schema"]["properties"]


def test_analyst_extraction_schema_covers_change_types():
    from engine.analyst.schema import (
        ANALYST_EXTRACTION_SCHEMA,
        ANALYST_VALIDATOR_SCHEMA,
        analyst_extraction_change_types,
        analyst_structured_kwargs,
        analyst_validator_structured_kwargs,
    )

    types = set(analyst_extraction_change_types())
    items = ANALYST_EXTRACTION_SCHEMA["properties"]["changes"]["items"]["anyOf"]
    consts = {row["properties"]["type"]["const"] for row in items}
    assert types == consts
    assert ANALYST_EXTRACTION_SCHEMA["properties"]["changes"]["maxItems"] == 4
    assert ANALYST_EXTRACTION_SCHEMA["required"] == ["changes"]
    assert ANALYST_VALIDATOR_SCHEMA["required"] == ["validations"]
    kw = analyst_structured_kwargs()
    assert kw["json_schema_name"] == "analyst_extraction"
    assert kw["json_schema_strict"] is False
    vkw = analyst_validator_structured_kwargs()
    assert vkw["json_schema_name"] == "analyst_validator"
    assert vkw["json_schema_strict"] is False


def test_run_extractor_passes_json_schema():
    from engine.analyst import run_extractor

    captured = {}

    def fake_ask(*_a, **kw):
        captured.update(kw)
        return '{"changes": []}', 0, 0, ""

    parsed = run_extractor(
        "Ren listens.",
        '{"Ren Carver": {"status.mood": "guarded"}}',
        fake_ask,
        roster=["Ren Carver"],
        extraction_mode="social",
    )
    assert parsed == []
    assert captured.get("json_schema_name") == "analyst_extraction"
    assert captured.get("json_schema_strict") is False
    assert captured["json_schema"]["required"] == ["changes"]
    social_consts = {
        row["properties"]["type"]["const"]
        for row in captured["json_schema"]["properties"]["changes"]["items"]["anyOf"]
    }
    assert "vitals_delta" not in social_consts


def test_run_bulk_validator_passes_json_schema():
    from engine.analyst import run_bulk_validator_detailed

    captured = {}

    def fake_ask(*_a, **kw):
        captured.update(kw)
        return '{"validations": [{"id": 0, "status": "clean", "reason": "ok"}]}', 0, 0, ""

    out = run_bulk_validator_detailed(
        [(0, {"type": "attribute", "entity": "Ren", "attribute": "status.mood", "new_value": "irritated"})],
        {"Ren": {"status.mood": "calm"}},
        fake_ask,
    )
    assert out[0]["status"] == "clean"
    assert captured.get("json_schema_name") == "analyst_validator"
    assert "validations" in captured["json_schema"]["properties"]


def test_schema_shaped_extractor_json_parses_without_fences():
    from engine.analyst import parse_analyst_extraction

    fenced = "```json\n{not valid\n```"
    assert parse_analyst_extraction(fenced) == []
    shaped = json.dumps({
        "changes": [
            {
                "type": "attribute",
                "entity": "Mira",
                "attribute": "location.current",
                "new_value": "Ember Market",
                "confidence": 0.9,
            }
        ]
    })
    parsed = parse_analyst_extraction(shaped, known_entities=["Mira"])
    assert len(parsed) == 1
    assert parsed[0]["entity"] == "Mira"
    assert parsed[0]["new_value"] == "Ember Market"


def test_structured_output_mode_by_provider():
    from engine.llm_router.capabilities import structured_output_mode

    assert structured_output_mode("groq", "openai/gpt-oss-20b", schema_requested=True) == "json_schema"
    assert structured_output_mode("groq", "llama-3.3-70b-versatile", schema_requested=True) == "json_object"
    assert structured_output_mode(
        "groq", "openai/gpt-oss-20b", schema_requested=True, schema_dropped=True
    ) == "json_object"
    assert structured_output_mode("ollama", "llama3.1:8b", schema_requested=True) == "json_schema"
    assert structured_output_mode("gemini", "gemini-3.5-flash", schema_requested=True) == "json_schema"
    assert structured_output_mode("anthropic", "claude-haiku", schema_requested=True) == "json_schema"
    assert structured_output_mode("gemini", "gemini-3.5-flash", schema_requested=False) == "prompt_only"


def test_groq_schema_failure_detects_generated_json_mismatch():
    from engine.provider_json_schema import groq_error_is_schema_failure

    assert groq_error_is_schema_failure(
        "Generated JSON does not match the expected schema. Please adjust your prompt."
    )
    assert groq_error_is_schema_failure("invalid json_schema for response_format")
    assert not groq_error_is_schema_failure("rate limit exceeded")


def test_groq_schema_retry_sets_dropped_flag():
    from engine.provider_json_schema import (
        consume_schema_dropped,
        groq_json_schema_retry_payload,
        reset_schema_dropped,
    )

    reset_schema_dropped()
    payload = {
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "analyst_extraction", "schema": {"type": "object"}},
        }
    }
    assert groq_json_schema_retry_payload(payload) is True
    assert payload["response_format"] == {"type": "json_object"}
    assert consume_schema_dropped() is True
    assert consume_schema_dropped() is False
