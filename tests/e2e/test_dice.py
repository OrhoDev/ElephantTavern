"""Dice in a real game: off at first, one roll per try, and the same roll for every take."""

from __future__ import annotations


def _asked(app):
    return [r["prompt"] for r in app.mock.requests if r["kind"] == "structured" and "<person>" in r["prompt"]]


def _latest(app):
    return app.get("/turn/latest")


def test_a_roll_is_shown_and_survives_regenerate_and_reload(app):
    app.play_world(systems={"rolls": True})
    app.turn("I help Ren stack the crates.")
    app.settle()
    assert len(_asked(app)) == 1 and not _latest(app).get("roll_line")
    assert "<roll>" not in app.mock.narrator_prompts()[-1]

    app.mock.dice = lambda _p: {"roll": True, "action": "climb the gate", "difficulty": "hard"}
    app.turn("I climb the gate before anyone looks.")
    app.settle()
    shown = _latest(app)["roll_line"]
    assert shown.startswith("Climb the gate (hard): rolled ") and "needed 15" in shown
    outcome = app.mock.narrator_prompts()[-1].split("<roll>")[1].split("</roll>")[0]
    assert "Jordan Reed tries to climb the gate." in outcome

    for _ in range(3):
        app.post("/turn/regenerate", {})
        app.settle()
        assert _latest(app)["roll_line"] == shown, "a new take is no second try"
        assert outcome in app.mock.narrator_prompts()[-1]
    assert len(_asked(app)) == 2, "and nobody is asked again"

    session = app.post("/save")["session_id"]
    app.restart()
    app.post("/load", {"session_id": session})
    assert _latest(app)["roll_line"] == shown

    app.mock.dice = lambda _p: {"roll": False, "action": "", "difficulty": "easy"}
    app.turn("I wave at Ren.")
    app.settle()
    assert not _latest(app).get("roll_line") and "<roll>" not in app.mock.narrator_prompts()[-1]


def test_the_player_can_roll_while_dice_are_off(app):
    app.play_world()
    app.turn("I climb the gate.")
    app.settle()
    assert not _asked(app)
    turns = app.get("/session/live")["turn_count"]
    usage = app.turn("/roll")
    assert "Usage: /roll" in str(usage["panels"]) and app.get("/session/live")["turn_count"] == turns

    app.turn("/roll easy I climb the gate.")
    app.settle()
    assert _latest(app)["roll_line"].startswith("Easy: rolled ")
    prompt = app.mock.narrator_prompts()[-1]
    assert "<roll>" in prompt and "/roll easy" not in prompt
    app.turn("I look around.")
    app.settle()
    assert "/roll easy" not in app.mock.narrator_prompts()[-1], "nor in the history"
