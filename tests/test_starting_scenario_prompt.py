from engine.context.runtime import _starting_scenario_prompt_block
from engine.context import build_prompt
from engine.turn_history import compact_live_history, ingest_narrator_turn, ingest_player_turn
from tests.helpers.prompt_ctx import ashfallish_ctx as _ashfallish_ctx


def test_starting_scenario_stays_while_active():
    ctx = {"starting_scenario": "They are at home in the apartment.", "starting_scenario_active": True}
    block = _starting_scenario_prompt_block(ctx, 0)
    assert "apartment" in block
    assert "already seen" in block
    assert "apartment" in _starting_scenario_prompt_block(ctx, 1)
    assert "apartment" in _starting_scenario_prompt_block(ctx, 5)


def test_starting_scenario_empty():
    assert _starting_scenario_prompt_block({}, 0) == ""


def test_starting_scenario_inactive_flag_suppresses_block():
    ctx = {
        "starting_scenario": "They are at home in the apartment.",
        "starting_scenario_active": False,
    }
    assert _starting_scenario_prompt_block(ctx, 0) == ""


def test_build_prompt_keeps_starting_scenario_after_turn_zero():
    ctx = _ashfallish_ctx(combat=False)
    ctx["turn_count"] = 1
    ctx["starting_scenario"] = "Ash drifts over the crossing. Toll argument at the gate."
    ctx["starting_scenario_active"] = True
    prompt = build_prompt(ctx, "I ask about the toll.")
    assert "<starting_scenario>" in prompt
    assert "Toll argument" in prompt


def test_build_prompt_omits_starting_scenario_after_epoch_compact():
    ctx = _ashfallish_ctx(combat=False)
    ctx["turn_count"] = 3
    ctx["starting_scenario"] = "Ash drifts over the crossing. Toll argument at the gate."
    ctx["starting_scenario_active"] = True
    ctx["max_his_size"] = 4
    hist = []
    for i in range(4):
        hist.append(ingest_player_turn(f"p{i}"))
        hist.append(ingest_narrator_turn(f"n{i}"))
    ctx["history"] = hist
    out = compact_live_history(ctx)
    assert out["compacted"] is True
    assert ctx["starting_scenario"] == ""
    assert ctx["starting_scenario_active"] is False
    prompt = build_prompt(ctx, "I ask about the toll.")
    assert "<starting_scenario>" not in prompt
