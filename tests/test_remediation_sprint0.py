"""Sprint 0 remediation regression tests."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from engine.memory_store import ensure_memory_event_id, resolve_memory_event_id


def test_memory_event_id_stable_for_uuid():
    ctx = {"memory_session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890"}
    a = ensure_memory_event_id(ctx)
    b = ensure_memory_event_id(ctx)
    assert a == b
    assert a > 0
    assert ctx["memory_event_id"] == a


def test_resolve_memory_event_id_from_digit_string():
    ctx = {"memory_session_id": "42"}
    assert resolve_memory_event_id(ctx) == 42


def test_pipeline_sets_parsed_intent_before_narration():
    """Regression: run() must use self.tc when staging narration (not bare tc)."""
    from engine.pipeline import TurnPipeline

    state = MagicMock()
    state.config = {"system_math": {}}
    char = {
        "name": "Jordan Reed",
        "state": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50, "cooldowns": {}},
    }
    ctx = {
        "state_manager": state,
        "characters": [char],
        "user_character": "Jordan Reed",
        "scene": "Ashfall Crossing",
        "world_state": "",
        "history": [],
        "turn_count": 0,
        "systems": {},
        "chrono": {},
        "session_prefs": {},
        "use_inventory": True,
    }
    pipeline = TurnPipeline("Hello there.", ctx)

    async def fake_referee_intent():
        pipeline.tc.parsed_decisions = {"npcs": []}
        pipeline.tc.rule_violation = None

    async def fake_narration():
        pipeline.tc.final_output = "The ash settles."
        pipeline.tc.response = "The ash settles."
        pipeline.tc.status = "ACTIVE"
        pipeline.tc.early_exit = False

    async def fake_post_turn():
        pipeline.tc.result = {"narration_text": pipeline.tc.final_output}

    with patch.object(pipeline, "_stage_parallel_referee_intent", fake_referee_intent), patch.object(
        pipeline, "_stage_llm_narration", fake_narration
    ), patch.object(pipeline, "_stage_post_turn_sync", fake_post_turn), patch.object(
        pipeline, "_stage_combat_math", return_value=None
    ), patch.object(
        pipeline, "_prep_validation_context", return_value=None
    ):
        result = asyncio.run(pipeline.run())

    assert pipeline.tc.context.get("_parsed_intent") == {"npcs": []}
    assert "error" not in (result or {})


def test_slash_command_preflight_no_name_error():
    from engine.pipeline import TurnPipeline

    state = MagicMock()
    state.config = {"system_math": {}}
    char = {
        "name": "Test",
        "state": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50, "cooldowns": {}},
    }
    ctx = {
        "state_manager": state,
        "characters": [char],
        "user_character": "Test",
        "scene": "test",
        "world_state": "",
        "history": [],
        "turn_count": 0,
        "systems": {},
        "chrono": {},
        "session_prefs": {},
        "use_inventory": True,
    }
    pipeline = TurnPipeline("/inv", ctx)
    result = asyncio.run(pipeline.run())
    assert result is not None
    assert result.get("diagnostics", {}).get("command_mode") is True


def test_ollama_uses_routed_model():
    from engine import engine_local

    with patch.object(engine_local, "_do_ollama_request") as mock_req:
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "response": "ok",
            "prompt_eval_count": 1,
            "eval_count": 1,
        }
        mock_req.return_value = mock_resp
        engine_local.ask("hi", model="llama3.2:3b")
        payload = mock_req.call_args[0][0]
        assert payload.get("model") == "llama3.2:3b"
