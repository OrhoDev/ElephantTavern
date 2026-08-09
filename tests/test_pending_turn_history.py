from engine.context.runtime import (
    commit_pending_turn_to_history,
    set_pending_turn,
)


def _minimal_ctx(**overrides):
    ctx = {
        "scene": "kitchen",
        "history": [],
        "max_his_size": 10,
        "turn_count": 1,
        "characters": [{"name": "Kim", "state": {}}],
        "user_character": "Jack",
        "systems": {"techniques": False, "inventory": False},
        "rp_style": "balanced",
        "state_manager": type("SM", (), {"config": {"system_runtime": {}}})(),
        "token_economy": {},
        "important": [],
        "world_state": "",
        "global_inventory": [],
    }
    ctx.update(overrides)
    return ctx


def test_pending_turn_not_in_history_until_commit():
    ctx = _minimal_ctx()
    set_pending_turn(ctx, "Go to Costco.", "Kim shrugs.")
    assert ctx.get("_pending_turn")
    assert not ctx.get("history")

    committed = commit_pending_turn_to_history(ctx)
    assert committed is True
    assert ctx.get("_pending_turn") is None
    assert ctx["history"] == [
        {"role": "player", "content": "Go to Costco."},
        {"role": "narrator", "content": "Kim shrugs."},
    ]
