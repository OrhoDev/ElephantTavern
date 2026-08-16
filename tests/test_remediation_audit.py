"""Tests for audit remediation (memory_store, routing, context)."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from engine.memory_store import (
    _connect,
    create_entity,
    get_active_attributes,
    get_entity_id_by_name,
    set_attribute,
)


def test_create_entity_idempotent():
    name = "Remediation Idempotent Entity"
    id1 = create_entity(name, "character", world_id="test")
    id2 = create_entity(name, "character", world_id="test")
    assert id1 == id2
    assert id1 > 0


def test_create_entity_case_insensitive_lookup():
    eid = create_entity("CaseTest NPC", "character", world_id="test")
    assert get_entity_id_by_name("casetest npc", world_id="test") == eid


def test_set_attribute_no_duplicate_active_rows():
    eid = create_entity("Dup Attr Test", "character", world_id="test")
    set_attribute(eid, "status.mood", "calm", "str")
    set_attribute(eid, "status.mood", "hostile", "str")
    attrs = get_active_attributes(eid)
    assert attrs["status.mood"] == "hostile"
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
            (eid, "status.mood"),
        ).fetchone()
        assert int(row["n"]) == 1
    finally:
        conn.close()


def test_create_context_sets_memory_isolated():
    from engine.context import create_context

    sm = MagicMock()
    sm.config = {"system_runtime": {}}
    ctx = create_context(sm, memory_isolated=True)
    assert ctx.get("memory_isolated") is True


def test_openai_stream_yields_whole_message():
    from engine.llm_router import _call_provider_stream
    from engine.model_config import ModelAssignment

    assignment = ModelAssignment(
        provider="openai",
        model="gpt-4o-mini",
        temperature=0.2,
        max_tokens=64,
    )

    def _fake_ask(prompt, system="", **kwargs):
        return "Hello from OpenAI", 1, 1, ""

    async def _run():
        with patch("engine.engine_openai.ask", side_effect=_fake_ask):
            stream = await _call_provider_stream(assignment, "hi", "sys")
            return [c async for c in stream]

    chunks = asyncio.run(_run())
    assert chunks == ["Hello from OpenAI"]
