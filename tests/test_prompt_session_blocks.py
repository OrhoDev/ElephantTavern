"""Session prefs / chrono blocks injected into narrator prompts."""

from engine.context import (
    _chrono_prompt_block,
    _narration_length_hint,
    _session_atmosphere_block,
)
from engine.context.prompt_blocks import should_surface_time


def test_chrono_block_omitted_when_time_not_salient():
    ctx = {
        "chrono": {"enabled": True, "day": 2, "minutes": 90, "start_weekday": 0},
    }
    assert _chrono_prompt_block(ctx, "Where's Scott?", "") == ""
    assert _chrono_prompt_block(ctx, "hello", "") == ""


def test_chrono_block_when_time_is_salient():
    ctx = {
        "chrono": {"enabled": True, "day": 2, "minutes": 90, "start_weekday": 0},
    }
    block = _chrono_prompt_block(ctx, "What time is it?", "")
    assert "<world_time>" in block
    assert "Day: 2" in block
    assert "Monday" in block
    assert "01:30" in block
    assert "salient" in block.lower()


def test_should_surface_time_ignores_broad_false_positives():
    assert should_surface_time("I'll open the door later today") is False
    assert should_surface_time("What time is practice?") is True
    assert should_surface_time("Meet me at 09:15") is True


def test_chrono_block_disabled_is_empty():
    assert _chrono_prompt_block({"chrono": {"enabled": False}}, "What time is it?", "") == ""


def test_atmosphere_block_weather_and_temp():
    ctx = {"session_prefs": {"weather": "Rain", "temp": "Chilly"}}
    block = _session_atmosphere_block(ctx)
    assert "Weather: Rain" in block
    assert "Temperature: Chilly" in block


def test_narration_length_from_verbosity_and_response_length():
    brief = _narration_length_hint(
        {"session_prefs": {"narration_verbosity": "brief"}, "response_length": "long"},
    )
    assert "brief" in brief.lower()
    vivid = _narration_length_hint({"response_length": "long"})
    assert "vivid" in vivid.lower()
