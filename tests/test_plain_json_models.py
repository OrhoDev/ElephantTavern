"""Models that cannot take a JSON Schema must be told the field names in words.

DeepSeek, Qwen and most Groq models only promise "some JSON". The prompt told them to
follow a schema they were never shown, so they made up field names, and the parser
threw the facts away. The answers below are real ones from DeepSeek.
"""

from __future__ import annotations

import json

import pytest

from engine.analyst.extract import parse_analyst_extraction
from engine.analyst.schema import build_extraction_schema
from engine.provider_json_schema import apply_groq_schema, groq_json_schema_retry_payload
from engine.providers.openai_compat import _apply_compat_response_format

CAST = ["Jordan Reed", "Ren Carver"]
SCHEMA = build_extraction_schema("social")


def _request():
    return {
        "model": "deepseek-chat",
        "messages": [{"role": "system", "content": "Extract facts."}, {"role": "user", "content": "The turn."}],
    }


def _assert_told_the_shape(params):
    assert params["response_format"] == {"type": "json_object"}
    system, user = params["messages"]
    assert system["content"].startswith("Extract facts.")
    assert '"new_value"' in system["content"] and '"audiences"?' in system["content"]
    assert user["content"] == "The turn."


def test_a_plain_json_model_is_told_the_field_names():
    compat, groq = _request(), _request()
    _apply_compat_response_format(compat, "deepseek", SCHEMA, "facts", strict=False)
    _assert_told_the_shape(compat)
    apply_groq_schema(groq, SCHEMA, "facts", strict=False, model_id="llama-3.1-8b-instant")
    _assert_told_the_shape(groq)

    refused = _request()
    apply_groq_schema(refused, SCHEMA, "facts", strict=False, model_id="openai/gpt-oss-20b")
    assert refused["messages"] == _request()["messages"], "this one gets the schema itself"
    assert groq_json_schema_retry_payload(refused)
    _assert_told_the_shape(refused)


@pytest.mark.parametrize(
    "change",
    [
        {"entity": "Jordan Reed", "path": "knowledge.home", "value": "Vellmouth"},
        {"entity": "Jordan Reed", "knowledge.home": "Vellmouth"},
        {"subject": "Jordan Reed", "knowledge": {"home": "Vellmouth"}},
        {"type": "knowledge", "subject": "Jordan Reed", "predicate": "home", "value": "Vellmouth"},
        {"type": "attribute", "entity": "Jordan Reed", "attribute": "knowledge.home", "new_value": "Vellmouth"},
    ],
)
def test_a_fact_in_any_of_these_shapes_is_kept(change):
    (row,) = parse_analyst_extraction(json.dumps({"changes": [change]}), CAST)
    assert (row["type"], row["entity"], row["attribute"], row["new_value"]) == (
        "attribute", "Jordan Reed", "knowledge.home", "Vellmouth",
    )


def test_a_bond_is_still_a_bond():
    change = {"type": "relation", "subject": "Ren Carver", "predicate": "distrusts", "object": "Jordan Reed"}
    (row,) = parse_analyst_extraction(json.dumps({"changes": [change]}), CAST)
    assert (row["type"], row["predicate"]) == ("relation", "distrusts")
