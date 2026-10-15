from engine.context.runtime import _starting_scenario_prompt_block
from engine.context import build_prompt
from tests.test_prompt_hygiene_sizes import _ashfallish_ctx


def test_starting_scenario_only_on_turn_zero():
    ctx = {"starting_scenario": "They are at home in the apartment."}
    block = _starting_scenario_prompt_block(ctx, 0)
    assert "apartment" in block
    assert "already shown" in block
    assert _starting_scenario_prompt_block(ctx, 1) == ""
    assert _starting_scenario_prompt_block(ctx, 5) == ""


def test_starting_scenario_empty():
    assert _starting_scenario_prompt_block({}, 0) == ""


def test_build_prompt_omits_starting_scenario_after_turn_zero():
    ctx = _ashfallish_ctx(combat=False)
    ctx["turn_count"] = 1
    prompt = build_prompt(ctx, "I ask about the toll.")
    assert "<starting_scenario>" not in prompt
