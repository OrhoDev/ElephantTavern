"""A week passes: others get things done, the next reply knows, and a rewind undoes it."""

from __future__ import annotations


def _moves(prompt):
    return [
        {"n": n, "did": f"Deed number {n}.", "news": f"Sign number {n}."}
        for n in range(1, prompt.count("\n   Now: ") + 1)
    ]


def _asked(app):
    return [r["prompt"] for r in app.mock.requests if r["kind"] == "structured" and r["prompt"].startswith("Time that passed")]


def test_a_week_away(app):
    app.play_world()
    app.mock.moves = _moves
    app.turn("I help Ren stack the crates.")
    app.settle()
    app.turn("I look at the carts.")
    app.settle()
    assert not _asked(app), "no story time, no moves"

    app.turn("/pass 1w")
    turn = app.turn("I come back to the stall.")
    app.settle()
    (question,) = _asked(app)
    assert "Time that passed: 7 days." in question and "Wants: " in question
    assert "Ren Carver" not in question, "he was with the player"
    assert turn["diagnostics"]["goal_moves"]["moved"] == 3
    prompt = app.mock.narrator_prompts()[-1]
    assert "[NEWS]" in prompt and "Sign number 1." in prompt
    assert "Deed number" not in prompt, "nobody here did it, so nobody here can say so"
    assert "7 days went by" in prompt

    app.turn("I look at the carts.")
    app.settle()
    assert len(_asked(app)) == 1
    assert "went by" not in app.mock.narrator_prompts()[-1], "said once"

    app.post("/turn/regenerate", {})
    app.settle()
    assert len(_asked(app)) == 1 and "Sign number 1." in app.mock.narrator_prompts()[-1]


def test_the_switch_turns_it_off(app):
    app.play_world()
    app.post("/session/play_prefs", {"offscreen_enabled": False})
    app.turn("I help Ren stack the crates.")
    app.settle()
    app.turn("/pass 168h")
    app.turn("I come back to the stall.")
    app.settle()
    assert not _asked(app) and "[NEWS]" not in app.mock.narrator_prompts()[-1]
