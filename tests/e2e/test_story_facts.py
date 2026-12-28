"""Facts the narrator records must outlive the analyst, drafts, rewinds and restarts."""

from __future__ import annotations

import pytest

from tests.helpers.mock_model import beat

GIFT_PROSE = (
    "Ren Carver turns the silver compass over in both hands, thumbs the scratched lid open, "
    "and watches the needle settle. {tail} The lantern sways over the gate while the last "
    "carts roll through, and the ash keeps falling on the rail between them, slow and grey."
)
TAKE = 'item Ren Carver "silver compass" take'
GIVE = "I hand Ren my silver compass."


def gift(tail: str = "It goes into an inside pocket.") -> str:
    return beat(GIFT_PROSE.format(tail=tail), TAKE)


def cards(live: dict) -> dict[str, str]:
    return {c["label"]: c["holder"] for c in live["ledger"]["cards"]}


def pocket(live: dict, name: str) -> list[str]:
    char = next(c for c in live["characters"] if c["name"] == name)
    return [item.get("name") or item["id"] for item in (char.get("state") or {}).get("inventory") or char.get("inventory") or []]


HELD = {"Silver Compass": "Ren Carver"}


@pytest.fixture
def gifted(app):
    app.play_world()
    app.mock.narrate = lambda _p: gift()
    turn = app.turn(GIVE)
    assert cards(turn) == HELD
    assert turn["diagnostics"]["analyst_pipeline"].get("deferred"), "needs the analyst path"
    return app


def test_card_survives_the_background_analyst(gifted):
    live = gifted.settle()
    assert cards(live) == HELD
    assert "Silver Compass" in pocket(live, "Ren Carver")


def test_card_survives_a_restart_and_reaches_a_later_prompt(gifted):
    gifted.settle()
    sid = gifted.post("/save")["session_id"]
    gifted.restart()
    gifted.post("/load", {"session_id": sid})
    live = gifted.get("/session/live")
    assert cards(live) == HELD
    assert "Silver Compass" in pocket(live, "Ren Carver")

    gifted.mock.narrate = lambda _p: beat()
    gifted.turn("I ask Ren about the silver compass.")
    assert "silver compass" in gifted.mock.narrator_prompts()[-1].lower()


def test_switching_drafts_swaps_the_facts_with_the_text(gifted):
    gifted.settle()
    gifted.mock.narrate = lambda _p: beat()
    regenerated = gifted.post("/turn/regenerate", {})
    assert regenerated["draft_count"] == 2
    live = gifted.settle()
    assert cards(live) == {}
    assert "Silver Compass" not in pocket(live, "Ren Carver")

    gifted.post("/turn/draft/select", {"draft_index": 0})
    live = gifted.settle()
    assert cards(live) == HELD
    assert "Silver Compass" in pocket(live, "Ren Carver")

    gifted.post("/turn/draft/select", {"draft_index": 1})
    live = gifted.settle()
    assert cards(live) == {}


def test_failed_regenerate_keeps_the_facts(gifted):
    gifted.settle()
    gifted.mock.fault = "error"
    response = gifted.http.post("/turn/regenerate", json={})
    assert response.status_code != 200 or response.json().get("error")
    assert cards(gifted.settle()) == HELD


def test_rewind_keeps_facts_up_to_that_turn_and_drops_later_ones(gifted):
    first = gifted.settle()["turn_count"]
    gifted.mock.narrate = lambda _p: beat(
        GIFT_PROSE.format(tail="Then a brass lantern changes hands too."),
        'item Ren Carver "brass lantern" take',
    )
    gifted.turn("I hand Ren my brass lantern.")
    assert set(cards(gifted.settle())) == {"Silver Compass", "Brass Lantern"}

    gifted.post("/session/rewind", {"turn": first})
    live = gifted.settle()
    assert cards(live) == HELD
    assert pocket(live, "Ren Carver").count("Silver Compass") == 1
    assert "Brass Lantern" not in pocket(live, "Ren Carver")


def test_the_narrator_is_told_what_play_has_settled(app):
    """The player could read these facts in the side panel; the narrator never saw them."""
    app.play_world()
    app.mock.narrate = lambda _p: beat(
        GIFT_PROSE.format(tail="Dogs frighten Ren Carver badly, he admits."),
        'fact Ren Carver fear "terrified of dogs"',
    )
    app.turn("I ask Ren what scares him.")
    app.settle()
    app.mock.narrate = lambda _p: beat()
    app.turn("I look at the sky.")
    prompt = app.mock.narrator_prompts()[-1]
    assert "Ren Carver, fear: terrified of dogs" in prompt
