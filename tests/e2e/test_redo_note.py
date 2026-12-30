"""A note on a redo reaches the narrator once, and stays out of the story."""

from __future__ import annotations

NOTE = "colder & shorter"


def _last_reply(app):
    draft = app.get("/turn/latest")
    return str(draft.get("narration_text") or "").strip()


def test_the_note_steers_one_take_only(app):
    app.play_world()
    app.turn("I help Ren stack the crates.")
    app.settle()
    first = _last_reply(app)
    assert first

    redone = app.post("/turn/regenerate", {"note": f"  {NOTE} "})
    app.settle()
    prompt = app.mock.narrator_prompts()[-1]
    directive = prompt.split("<player_directive>")[1]
    assert "colder &amp; shorter" in directive.split("</player_directive>")[0]
    replaced = directive.split("<replaced_take>")[1].split("</replaced_take>")[0]
    assert first.split("\n")[0][:40] in replaced, "the narrator sees the reply it is changing"
    assert redone["user_input"] == "I help Ren stack the crates." and redone["draft_count"] == 2

    app.post("/turn/regenerate", {})
    app.settle()
    assert "<player_directive>" not in app.mock.narrator_prompts()[-1], "the next redo starts clean"
    app.turn("I look at the carts.")
    app.settle()
    last = app.mock.narrator_prompts()[-1]
    assert "colder" not in last and "<replaced_take>" not in last


def test_a_note_that_is_too_long_is_refused(app):
    app.play_world()
    app.turn("I help Ren stack the crates.")
    app.settle()
    assert app.http.post("/turn/regenerate", json={"note": "x" * 601}).status_code == 422
    assert app.http.post("/turn/regenerate", json={"note": "warmer"}).status_code == 200
