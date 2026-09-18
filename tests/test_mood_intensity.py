"""Mood intensity clamp for analyst attributes."""

from engine.analyst_attributes import clamp_mood_transition, mood_tier, requires_validator_llm


def test_mood_tier_ladder():
    assert mood_tier("calm") == 0
    assert mood_tier("irritated") == 1
    assert mood_tier("angry") == 2
    assert mood_tier("furious") == 3
    assert mood_tier("quietly furious") == 3


def test_clamp_blocks_calm_to_furious_jump():
    value, flag = clamp_mood_transition("furious", "calm")
    assert value == "irritated"
    assert flag == "mood_intensity_clamped"


def test_clamp_allows_one_step():
    value, flag = clamp_mood_transition("angry", "irritated")
    assert value == "angry"
    assert flag is None


def test_clamp_blank_prior_treats_as_calm():
    value, flag = clamp_mood_transition("furious", None)
    assert value == "irritated"
    assert flag == "mood_intensity_clamped"


def test_mood_requires_validator_llm():
    assert requires_validator_llm(
        {"type": "attribute", "attribute": "status.mood", "confidence": 0.95}
    )
    assert not requires_validator_llm(
        {"type": "attribute", "attribute": "location.current", "confidence": 0.95}
    )
