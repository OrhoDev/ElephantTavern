"""Player pins ride in the narrator prompt and stay capped."""

from engine.context import build_prompt, create_context
from engine.pins import PIN_CAP, pin_lines_for_prompt, toggle_pin
from engine.state_manager import StateManager


def _ctx():
    sm = StateManager(world_name="standalone", enable_retriever=False)
    ctx = create_context(
        state_manager=sm,
        characters=[{
            "name": "Ren Carver",
            "character_id": "ren",
            "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
        }],
        user_character="you",
        scene="Garage",
        mode="api",
    )
    ctx["important"] = []
    return ctx


def test_ninth_pin_drops_the_oldest():
    ctx = {"important": []}
    for n in range(1, PIN_CAP + 2):
        toggle_pin(ctx, turn=n, role="user", text=f"line {n}", pinned=True)
    pins = ctx["important"]
    assert len(pins) == PIN_CAP
    assert pins[0]["text"] == "line 2"
    assert pins[-1]["text"] == f"line {PIN_CAP + 1}"
    toggle_pin(ctx, turn=2, role="user", text="line 2", pinned=False)
    assert all(row["turn"] != 2 for row in ctx["important"])


def test_prompt_contains_pinned_snapshot_and_legacy_strings():
    ctx = _ctx()
    toggle_pin(ctx, turn=3, role="narrator", text="Keep the stall keys in the crate.", pinned=True)
    ctx["important"] = ["legacy string pin"] + ctx["important"]
    lines = pin_lines_for_prompt(ctx["important"])
    assert "legacy string pin" in lines
    assert "Keep the stall keys in the crate." in lines
    prompt = build_prompt(ctx, "Where are the keys?")
    assert "<pinned_memory>" in prompt
    assert prompt.find("<pinned_memory>") < prompt.find("<history>")
    assert "Keep the stall keys in the crate." in prompt
    assert "legacy string pin" in prompt
