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


@pytest.mark.asyncio
async def test_slash_command_preflight_no_name_error():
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
    result = await pipeline.run()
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
        payload = mock_req.call_args.kwargs.get("json") or {}
        assert payload.get("model") == "llama3.2:3b"
