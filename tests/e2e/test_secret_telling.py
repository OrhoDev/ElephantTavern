"""A secret of the sample world comes out in conversation, and an undo takes it back."""

from __future__ import annotations

import re

BODY = "packed with gray sand"


def _told(app):
    return [BODY in prompt for prompt in app.mock.narrator_prompts()]


def _questions(app):
    return [r["prompt"] for r in app.mock.requests if r["kind"] == "structured" and "<player_now>" in r["prompt"]]


def _turn(app, line):
    """The test model counts as one on the player's machine, which is asked on every third turn."""
    while app.get("/session/live")["turn_count"] % 3:
        asked = len(_questions(app))
        app.turn("I look at the carts.")
        app.settle()
        assert len(_questions(app)) == asked
    app.turn(line)
    app.settle()


def _ren_tells(prompt):
    row = next((line for line in prompt.splitlines() if BODY in line), "")
    number = re.match(r"(\d+)\. ", row)
    return {"tell": int(number.group(1)) if number else 0, "who": "Ren Carver"}


def test_ren_tells_only_after_a_yes(app):
    app.play_world()
    app.turn("I help Ren stack the crates.")
    app.settle()
    assert BODY in _questions(app)[-1] and not any(_told(app)), "asked, and still locked"

    app.mock.tells = _ren_tells
    _turn(app, '"I saw the seal on that crate, Ren. I can help you."')
    assert "Ren Carver tells Jordan Reed this, now:" in app.mock.narrator_prompts()[-1] and _told(app)[-1]

    app.mock.tells = lambda _p: {"tell": 0, "who": ""}
    _turn(app, "I nod slowly.")
    last = app.mock.narrator_prompts()[-1]
    assert BODY in last and "tells Jordan Reed this, now:" not in last, "known from here on, and not told twice"
    assert BODY not in _questions(app)[-1]

    app.post("/session/rewind", {"turn": 2})
    app.settle()
    _turn(app, "I ask Ren about the weather.")
    assert BODY in _questions(app)[-1] and not _told(app)[-1], "rewound to before it was told"


def test_another_draft_asks_again(app):
    app.play_world()
    app.mock.tells = _ren_tells
    app.turn('"What is in the crates, Ren?"')
    app.settle()
    assert _told(app)[-1]
    app.mock.tells = lambda _p: {"tell": 0, "who": ""}
    app.post("/turn/regenerate", {"stream": False})
    app.settle()
    assert not _told(app)[-1], "the new draft starts from before the secret was told"
