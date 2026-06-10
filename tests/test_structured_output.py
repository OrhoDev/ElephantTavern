"""Structured JSON schema routing for Architect / llm_router."""

from __future__ import annotations

import json

import pytest

from engine.structured_output import (
    openai_compatible_response_format,
    pop_json_schema_kwargs,
)
from engine.studio.world_analyst_schema import (
    ITEM_SUGGESTION_SCHEMA,
    TECHNIQUE_SUGGESTION_SCHEMA,
    WORLD_ANALYST_RESPONSE_SCHEMA,
)


def test_world_analyst_schema_requires_structured_technique_fields():
    tech = TECHNIQUE_SUGGESTION_SCHEMA
    assert "root_concept" in tech["properties"]
    assert "mechanism" in tech["properties"]
    assert "root_concept" in tech["required"]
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


def test_openai_compatible_response_format_strict():
    fmt = openai_compatible_response_format({"type": "object"}, "test_schema", strict=True)
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["name"] == "test_schema"


def test_run_character_analyst_passes_json_schema(monkeypatch):
    from engine.studio_analyst import run_character_analyst

    captured = {}

    def fake_ask(*_a, **kw):
        captured.update(kw)
        return json.dumps({
            "name": "Mira",
            "personality": "Calm",
            "speaking_style": "Direct",
            "background": "A guard.",
            "first_message": "Hello.",
            "example_dialogue": "",
            "world_fields": {},
            "suggested_relationships": [],
            "goals": [],
            "enemies": [],
            "suggested_techniques": [],
            "suggested_items": [],
        })

    monkeypatch.setattr("engine.studio_analyst._ask_architect", fake_ask)
    monkeypatch.setattr("engine.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")

    run_character_analyst("Mira is a guard.", None, schema_fields=[])
    assert captured.get("json_schema_name") == "character_analyst_response"
    assert captured.get("json_schema_strict") is False
    assert "suggested_techniques" in captured["json_schema"]["properties"]


def test_run_world_analyst_passes_json_schema(monkeypatch):
    from engine.studio_analyst import run_world_analyst

    captured = {}

    def fake_ask(*_a, **kw):
        captured.update(kw)
        return '{"world_draft":{"suggested_world_name":"X","intro_message":"","system_directive":"","narrator_style":"","forbidden_words":[],"terminology":{"magic_system":"","ultimate_move":"","energy":""},"mechanics":true,"lore":true,"system_math":{"health_stat":"HP","energy_stat":"Energy","base_max_health":100,"base_max_energy":100,"ability_tiers":[]}},"lore_sections":[],"suggested_schema_fields":[],"suggested_techniques":[],"suggested_items":[]}'

    monkeypatch.setattr("engine.studio_analyst._ask_architect", fake_ask)
    monkeypatch.setattr("engine.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")

    run_world_analyst("test prose", "w1")
    assert "json_schema" in captured
    assert captured["json_schema_name"] == "world_analyst_response"
    assert "suggested_techniques" in captured["json_schema"]["properties"]
