"""Shared inference.model must not replace per-task narrator and intent models."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from engine.llm_router import _provider_call_kwargs, _resolved_model
from engine.model_config import ModelAssignment
from engine.pipeline import TurnContextState, TurnPipeline


def test_router_uses_assignment_model_unless_this_call_passes_one():
    assignment = ModelAssignment("groq", "assigned-intent-model", max_tokens=100, temperature=0.2)
    plain = _provider_call_kwargs(assignment, {})
    assert plain["model"] == "assigned-intent-model"
    assert _resolved_model(assignment, {}) == "assigned-intent-model"

    overridden = _provider_call_kwargs(assignment, {"model": "explicit-task-model"})
    assert overridden["model"] == "explicit-task-model"
    assert _resolved_model(assignment, {"model": "explicit-task-model"}) == "explicit-task-model"


def test_intent_hop_does_not_copy_shared_inference_model_and_bad_json_invents_nothing():
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira",
        "base_techniques": ["ember-lance"],
        "state": {"stats": {"hp": 40, "max_hp": 40, "energy": 30, "max_energy": 50}},
    }
    context = {
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan", "is_player": True, "state": {}},
            mira,
        ],
        "user_character": "jordan",
        "inference": {
            "model": "shared-session-model",
            "decision_temperature": 0.15,
            "top_p": 0.9,
        },
        "token_economy": {},
        "groq_api_key_override": "gsk_session",
    }
    pipe = TurnPipeline.__new__(TurnPipeline)
    pipe.tc = TurnContextState(
        user_input="Tell Mira to use Ember Lance.",
        context=context,
        state=SimpleNamespace(config={}, techniques_catalog={}),
        sampling={"reasoning_effort": "low"},
    )
    captured = {}

    async def fake_ask(task, prompt, system="", routing_config=None, **kwargs):
        captured["task"] = task
        captured["kwargs"] = dict(kwargs)
        return "this is not json", 2, 1, "ok"

    async def _run():
        with patch(
            "engine.pipeline.turn_referee_intent.build_decision_prompt",
            return_value="PLAN",
        ), patch(
            "engine.pipeline.turn_referee_intent.llm_ask",
            side_effect=fake_ask,
        ):
            await pipe._stage_llm_decision()

    asyncio.run(_run())

    assert captured["task"] == "intent"
    assert "model" not in captured["kwargs"]
    assert captured["kwargs"]["reasoning_effort"] == "low"
    assert captured["kwargs"]["api_key"] == "gsk_session"
    assert captured["kwargs"]["top_p"] == 0.9
    assert pipe.tc.npc_decisions == ""
    assert pipe.tc.parsed_decisions is None
    blob = " ".join(str(evt.get("text") or "") for evt in pipe.tc.turn_events)
    assert "hold their positions" not in blob.lower()
    assert mira["state"]["stats"]["energy"] == 30


def test_narrator_hop_does_not_copy_shared_inference_model():
    context = {
        "characters": [],
        "user_character": "jordan",
        "inference": {
            "model": "shared-session-model",
            "narration_temperature": 0.7,
            "top_p": 0.91,
        },
        "token_economy": {},
        "groq_api_key_override": "gsk_session",
        "total_prompt_tokens": 0,
        "total_completion_tokens": 0,
        "turn_count": 0,
    }

    class _Assign:
        max_tokens = 200
        provider = "groq"
        model = "narrator-assigned-model"

    class _Chain:
        def primary(self):
            return _Assign()

    pipe = TurnPipeline.__new__(TurnPipeline)
    pipe.tc = TurnContextState(
        user_input="Look around.",
        context=context,
        state=SimpleNamespace(),
        sampling={"reasoning_effort": "medium"},
    )
    pipe.tc.verdict = "VALID"
    pipe.tc.tier = "tier3"
    pipe.tc.routing_config = {"narrator": _Chain()}
    pipe.stream_events = None
    captured = {}

    async def fake_gate(self, prompt, system, nar_kw, nar_max_i):
        captured["kw"] = dict(nar_kw)
        self.tc.response = "The lane is quiet and nobody moves."
        self.tc.final_output = self.tc.response
        return True, ""

    async def _run():
        with patch(
            "engine.context.compile_system_prompt",
            return_value="SYSTEM",
        ), patch(
            "engine.context.user_character_label_for_prompt",
            return_value="Jordan",
        ), patch(
            "engine.pipeline.turn_narration_stage.build_prompt",
            return_value="PROMPT",
        ), patch.object(
            type(pipe),
            "_narrator_with_quality_gate",
            fake_gate,
        ):
            await pipe._stage_llm_narration()

    asyncio.run(_run())

    assert "model" not in captured["kw"]
    assert captured["kw"]["reasoning_effort"] == "medium"
    assert captured["kw"]["api_key"] == "gsk_session"
    assert captured["kw"]["top_p"] == 0.91
    assert "logic_constraints" not in captured["kw"]
