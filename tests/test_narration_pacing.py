"""Narration pacing prefs (prose + cast) and play_prefs API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api as api_mod
from engine.narration_pacing import (
    CAST_TIERS,
    PROSE_TIERS,
    clamp_narration_temperature,
    clamp_regen_narration_temperature,
    narration_max_chars,
    narration_min_chars,
    narration_uses_json_schema,
    resolve_cast_tier,
    resolve_narration_output_mode,
    resolve_narrator_output_mode,
    resolve_prose_tier,
)
from engine.narration_panels.schemas import build_narration_schema


@pytest.fixture
def client():
    return TestClient(api_mod.app)


def test_regen_temperature_can_sit_above_a_normal_turn():
    assert clamp_narration_temperature(1.0) == 0.85
    assert clamp_regen_narration_temperature(1.0) == 1.0
    assert clamp_regen_narration_temperature(1.4) == 1.1


def test_resolve_prose_tier_expanded():
    assert resolve_prose_tier({"session_prefs": {"narration_verbosity": "rich"}}) == "rich"
    assert resolve_prose_tier({"session_prefs": {"narration_verbosity": "minimal"}}) == "minimal"
    assert resolve_prose_tier({"response_length": "short"}) == "brief"


def test_narration_min_chars_by_tier():
    assert narration_min_chars({"session_prefs": {"narration_verbosity": "minimal"}}) == 80
    assert narration_min_chars({"session_prefs": {"narration_verbosity": "vivid"}}) == 450
    assert narration_min_chars({}) == 200


def test_narration_max_chars_by_tier():
    assert narration_max_chars({"session_prefs": {"narration_verbosity": "normal"}}) == 1200
    assert narration_max_chars({"session_prefs": {"narration_verbosity": "vivid"}}) == 2800


def test_resolve_narrator_output_mode_defaults_tagged():
    assert resolve_narrator_output_mode({}) == "tagged_prose"
    assert resolve_narrator_output_mode(
        {"session_prefs": {"narration_output_format": "legacy_prose"}}
    ) == "tagged_prose"


def test_resolve_narration_output_mode_tiers(monkeypatch):
    from engine.llm_router.capabilities import StructuredOutputTier

    monkeypatch.setattr(
        "engine.llm_router.capabilities.resolve_tier",
        lambda *_a, **_k: StructuredOutputTier.JSON_SCHEMA_STRICT,
    )
    assert resolve_narration_output_mode({}, provider="openai", model="gpt-4o") == "structured_json"
    assert narration_uses_json_schema({"_narration_output_mode": "structured_json"}) is False
    assert narration_uses_json_schema({"_narration_output_mode": "prose"}) is False


def test_build_narration_schema_respects_context_min_length():
    schema = build_narration_schema([], context={"session_prefs": {"narration_verbosity": "brief"}})
    assert schema["properties"]["narration"]["minLength"] == 120
    assert schema["properties"]["narration"]["maxLength"] == 650
    default_schema = build_narration_schema([])
    assert default_schema["properties"]["narration"]["minLength"] == 200
    assert default_schema["properties"]["narration"]["maxLength"] == 1200


def test_truncate_prose_to_max_chars():
    from engine.narration_pacing import truncate_prose_to_max_chars

    long = ("Word. " * 400).strip()
    out = truncate_prose_to_max_chars(long, 120)
    assert len(out) <= 120


def test_resolve_cast_tier_default():
    assert resolve_cast_tier({}) == "focused"
    assert resolve_cast_tier({"session_prefs": {"narration_cast": "ensemble"}}) == "ensemble"


def test_play_prefs_accepts_narration_cast(client, monkeypatch):
    from api.state import GAME_SESSION
    from engine.context import create_context
    from engine.state_manager import StateManager

    sm = StateManager(world_name="standalone")
    ctx = create_context(state_manager=sm, characters=[], user_character="x", scene="Hall", mode="api")
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "t"
    try:
        r = client.post(
            "/api/session/play_prefs",
            json={"narration_cast": "social", "narration_verbosity": "rich"},
        )
        assert r.status_code == 200
        prefs = r.json().get("prefs") or {}
        assert prefs.get("narration_cast") == "social"
        assert prefs.get("narration_verbosity") == "rich"
        assert ctx["session_prefs"]["narration_cast"] == "social"
        assert ctx["response_length"] == "long"
    finally:
        GAME_SESSION.clear()


def test_play_prefs_rejects_unknown_cast(client, monkeypatch):
    from api.state import GAME_SESSION
    from engine.context import create_context
    from engine.state_manager import StateManager

    sm = StateManager(world_name="standalone")
    ctx = create_context(state_manager=sm, characters=[], user_character="x", scene="Hall", mode="api")
    ctx["session_prefs"]["narration_cast"] = "focused"
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "t"
    try:
        r = client.post("/api/session/play_prefs", json={"narration_cast": "crowd"})
        assert r.status_code == 200
        assert ctx["session_prefs"]["narration_cast"] == "focused"
    finally:
        GAME_SESSION.clear()


def test_prose_and_cast_tier_sets():
    assert "minimal" in PROSE_TIERS
    assert "ensemble" in CAST_TIERS
