from engine.context.runtime import _starting_scenario_prompt_block


def test_starting_scenario_only_on_turn_zero():
    ctx = {"starting_scenario": "They are at home in the apartment."}
    block = _starting_scenario_prompt_block(ctx, 0)
    assert "apartment" in block
    assert "already shown" in block
    assert _starting_scenario_prompt_block(ctx, 1) == ""
    assert _starting_scenario_prompt_block(ctx, 5) == ""


def test_starting_scenario_empty():
    assert _starting_scenario_prompt_block({}, 0) == ""
