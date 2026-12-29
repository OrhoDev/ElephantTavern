"""A small local model reads the running scene first, and old memories after it."""

from __future__ import annotations

import re

from tests.helpers.mock_model import beat


def test_old_memories_do_not_push_the_running_scene_out(app):
    app.play_world()  # the mock model has a window of 8192 tokens
    filler = "The queue shuffles up by one and the scribes keep stamping chits behind the glass. " * 14
    for n in range(1, 13):
        app.mock.narrate = lambda _p, n=n: beat(f"Bell number {n} rings over the lane. {filler}")
        assert "error" not in app.turn(f"I count bell {n}. " + "I keep my eyes on the carts and wait. " * 5)
        app.settle()
        told = [r["prompt"] for r in app.mock.requests if r["kind"] == "narration"][-1]
        scene = re.search(r"<history>.*?</history>", told, re.S).group(0)
        seen = [int(m) for m in re.findall(r"Bell number (\d+) rings", scene)]
        assert seen == list(range(n - len(seen), n)), "the newest turns, without a gap"
        assert len(seen) >= min(n - 1, 2)
    assert "[EPISODIC]" in told, "and memory still gets a share"
