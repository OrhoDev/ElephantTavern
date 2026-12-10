"""Regression tests for the runtime-truth pass: pairing, routing, sampling, embeds."""

from __future__ import annotations

import asyncio

from api.routers.session import SessionPlayPrefsBody, _apply_play_prefs_patch
from api.routers.settings import get_budget_settings, get_model_settings
from api.state import GAME_SESSION, sync_ui_prefs_into_context
from engine.context.runtime import compile_system_prompt, enqueue_event_embedding
from engine.model_config import ROUTING_MODE_LOCAL
from engine.pipeline import TurnContextState, TurnPipeline


def test_settings_models_live_overlay_shape(monkeypatch):
    monkeypatch.setattr("engine.model_config.load_routing_mode", lambda: ROUTING_MODE_LOCAL)
    payload = get_model_settings()
    assert payload["routing_mode"] == "local"
    assert "live" in payload
    live_narrator = payload["live"]["narrator"]["assignments"][0]
    stored_narrator = payload["narrator"]["assignments"][0]
    assert live_narrator["provider"] == "ollama"
    assert "provider" in stored_narrator


def test_budget_payload_includes_waterfall_fields():
    body = get_budget_settings()
    assert "prompt_total_max_chars" in body
    assert "waterfall_dialogue_chars" in body
    assert "waterfall_nce_share" in body
    assert "waterfall_memory_share" in body
    assert "rag_min_score" in body


def test_play_prefs_scene_patch_does_not_require_economy_preset():
    ctx = {
        "token_economy": {},
        "state_manager": type("SM", (), {"config": {}})(),
        "session_prefs": {},
        "chrono": {},
        "scene": "Old Yard",
    }
    _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(scene="Alley", token_economy_preset="aggressive"))
    assert ctx["scene"] == "Alley"
    assert ctx["token_economy"].get("skip_validation_llm") is not True


def test_compact_narration_system_shortens_compiled_prompt():
    full = compile_system_prompt("tier2", "Player", context={}, economy={})
    compact = compile_system_prompt(
        "tier2",
        "Player",
        context={},
        economy={"compact_narration_system": True},
    )
    assert "Write what these people do next." in full
    assert "<style_constraints>" in full
    assert "<style_constraints>" not in compact
    assert "Write what these people do next." in compact
    assert "Do not copy <voice_reference>" not in compact
    assert len(compact) < len(full)


def test_loaded_inference_copied_into_game_session():
    previous = dict(GAME_SESSION)
    try:
        GAME_SESSION.clear()
        GAME_SESSION["inference"] = {"top_p": 0.11, "narration_temperature": 0.9}
        ctx = {"inference": {"top_p": 0.88, "narration_temperature": 0.4}}
        GAME_SESSION["context"] = ctx
        GAME_SESSION["inference"] = dict(ctx["inference"])
        sync_ui_prefs_into_context()
        assert GAME_SESSION["inference"]["top_p"] == 0.88
        assert GAME_SESSION["context"]["inference"]["top_p"] == 0.88
        assert GAME_SESSION["context"]["inference"]["narration_temperature"] == 0.4
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(previous)


def test_intent_receives_sampling_top_p(monkeypatch):
    captured = {}

    async def fake_ask(task, prompt, **kw):
        captured["task"] = task
        captured["kw"] = kw
        return "not-json", 1, 1, "ok"

    monkeypatch.setattr("engine.pipeline.llm_ask", fake_ask)
    monkeypatch.setattr("engine.pipeline.build_decision_prompt", lambda *a, **k: "plan npcs")
    monkeypatch.setattr("engine.pipeline.get_decision_system_prompt", lambda: "sys")

    pipe = TurnPipeline.__new__(TurnPipeline)
    pipe.tc = TurnContextState(
        user_input="hello",
        context={"inference": {"top_p": 0.4}, "token_economy": {}},
        sampling={"top_p": 0.77, "decision_temperature": 0.2},
        diagnostics={},
    )
    asyncio.run(pipe._stage_llm_decision())
    assert captured["task"] == "intent"
    assert captured["kw"]["top_p"] == 0.77


def test_malformed_npc_intent_json_does_not_produce_hold_decisions(monkeypatch):
    """A bad intent payload must not be stored as NPCs choosing to hold."""
    calls = {"n": 0}

    async def fake_ask(task, prompt, **kw):
        calls["n"] += 1
        return "{not json", 1, 1, "ok"

    monkeypatch.setattr("engine.pipeline.llm_ask", fake_ask)
    monkeypatch.setattr("engine.pipeline.build_decision_prompt", lambda *a, **k: "plan npcs")
    monkeypatch.setattr("engine.pipeline.get_decision_system_prompt", lambda: "sys")

    pipe = TurnPipeline.__new__(TurnPipeline)
    pipe.tc = TurnContextState(
        user_input="I stay low.",
        context={
            "inference": {},
            "token_economy": {},
            "characters": [{"name": "Ren Carver", "state": {"stats": {"hp": 20, "max_hp": 20}}}],
        },
        diagnostics={},
    )
    asyncio.run(pipe._stage_llm_decision())

    decisions = pipe.tc.npc_decisions or ""
    assert calls["n"] == 1
    assert decisions.strip() == ""
    assert "hold" not in decisions.lower()
    assert pipe.tc.parsed_decisions is None
    assert pipe.tc.diagnostics.get("npc_decisions_parsed") is None
    assert pipe.tc.diagnostics.get("intent_parse") == "failed"
    warnings = [e for e in pipe.tc.turn_events if e.get("type") == "system"]
    assert any("Decision Engine malformed" in str(e.get("text") or "") for e in warnings)


def test_turn_commit_embeds_when_embedder_enabled(monkeypatch):
    from engine.context.runtime import commit_episodic_for_pending_turn, set_pending_turn

    called = {}

    def fake_enqueue(ctx, event_id, content):
        called["event_id"] = event_id
        called["content"] = content
        called["enabled"] = bool(ctx.get("memory_embeddings_enabled"))

    monkeypatch.setattr("engine.memory_store.replace_turn_episodic_event", lambda *a, **k: 17)
    monkeypatch.setattr("engine.memory_store.resolve_memory_event_id", lambda _ctx: 42)
    monkeypatch.setattr("engine.context.runtime.enqueue_event_embedding", fake_enqueue)

    ctx = {
        "systems": {"memory": True},
        "memory_embeddings_enabled": True,
        "user_character_label": "Jordan",
        "turn_count": 1,
        "characters": [],
    }
    set_pending_turn(ctx, '"Wait."', "Ren nods.", turn_number=1)
    assert commit_episodic_for_pending_turn(ctx) is True
    assert called["event_id"] == 17
    assert called["enabled"] is True
    assert "Jordan:" in called["content"]


def test_enqueue_event_embedding_gates_on_flag(monkeypatch):
    called = {"n": 0}

    def fake_embed(*args, **kwargs):
        called["n"] += 1

    monkeypatch.setattr("engine.memory.retrieval._embed_and_store_event", fake_embed)
    enqueue_event_embedding({"memory_embeddings_enabled": False}, 1, "text")
    enqueue_event_embedding({}, 1, "text")
    assert called["n"] == 0


def test_refresh_memory_embeddings_flag_flips_when_probe_succeeds(monkeypatch):
    from engine.memory.policy import refresh_memory_embeddings_flag

    monkeypatch.setattr(
        "engine.memory.policy.resolve_memory_embeddings_enabled",
        lambda _cfg: True,
    )
    ctx = {"turn_count": 5, "memory_embeddings_enabled": False}
    assert refresh_memory_embeddings_flag(ctx, {}) is True
    assert ctx["memory_embeddings_enabled"] is True
    assert ctx["_embed_probe_turn"] == 5
    assert refresh_memory_embeddings_flag(ctx, {}) is True
