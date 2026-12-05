"""Session prefs / chrono blocks injected into narrator prompts."""

from engine.context import (
    _chrono_prompt_block,
    _narration_length_hint,
    _session_atmosphere_block,
)
from engine.context.prompt_blocks import should_surface_time


def test_chrono_block_always_when_enabled():
    ctx = {
        "chrono": {"enabled": True, "day": 2, "minutes": 90, "start_weekday": 0},
    }
    for user_line in ("Where's Mira?", "hello", "What time is it?"):
        block = _chrono_prompt_block(ctx, user_line, "")
        assert "<world_time>" in block
        assert "Late Night" in block
        assert "Day:" not in block
        assert "Monday" not in block
        assert "01:30" not in block
    salient = _chrono_prompt_block(ctx, "What time is it?", "")
    mundane = _chrono_prompt_block(ctx, "hello", "")
    assert salient == mundane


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
    rich = _narration_length_hint({"session_prefs": {"narration_verbosity": "rich"}})
    assert "rich" in rich.lower()


def test_cast_directives_in_hint():
    from engine.narration_pacing import narration_cast_directives, prose_variety_cast_rule

    act, _ = narration_cast_directives({"session_prefs": {"narration_cast": "ensemble"}})
    assert "four" in act.lower()
    act_min, _ = narration_cast_directives({"session_prefs": {"narration_cast": "minimal"}})
    assert "one" in act_min.lower()
    rule = prose_variety_cast_rule({"session_prefs": {"narration_cast": "minimal"}})
    assert "brief" in rule.lower()
