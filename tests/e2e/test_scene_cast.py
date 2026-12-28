"""Who is in the scene follows the finished narration, not the player's line."""

from __future__ import annotations

import pytest

from tests.helpers.mock_model import beat

WALK = (
    "<scene_update>{place}</scene_update>\n{who}The lane runs down through wet ash and the fog closes "
    "behind the last cart. Vendors call their prices to nobody, and the lamps burn low along the wall."
)
ALONE = "<present>none</present>\n"
SITS_DOWN = (
    "He didn't look up when Jordan sat down beside him, just turned the brass scale over on his knee "
    "and watched the queue. The handcart stood a few feet off with the salt sacks stacked against the rail."
)
NOBODY = (
    "The stone by the gatepost is bare and cold. The handcart is gone, and so is whoever leaned on it. "
    "The queue shuffles up by one, and the scribes keep stamping chits behind the glass."
)
FIND = "I find Ren near the gatepost and sit down beside them."


def cast(live: dict) -> set[str]:
    return {c["name"] for c in live["characters"]}


def report(move: str, quote: str, who: str = "Ren Carver") -> list:
    return [{"type": "cast", "entity": who, "move": move, "quote": quote, "confidence": 0.9}]


def say(app, line: str, narration: str, changes: list | None = None) -> dict:
    app.mock.narrate = lambda _p: beat(narration)
    app.mock.changes = lambda _p: changes or []
    app.turn(line)
    return app.settle()


@pytest.fixture
def back_at_the_gate(app):
    app.play_world()
    live = say(app, "I tell Ren I'll be back later, and I walk alone to the Ember Market.", WALK.format(place="Ember Market", who=ALONE))
    assert "Ren Carver" not in cast(live), "the narrator said nobody came"
    live = say(app, "I walk back alone to the Crossing Gate.", WALK.format(place="Crossing Gate", who=ALONE))
    assert "Ren Carver" not in cast(live)
    return app


@pytest.mark.parametrize("line", ["I walk to the market, glad I'm not alone.", "I walk alone to the Ember Market."])
def test_the_narrator_decides_who_comes_along(app, line):
    app.play_world()
    assert "Ren Carver" in cast(say(app, line, WALK.format(place="Ember Market", who="")))


def test_the_player_overrules_the_narrators_list(app):
    app.play_world()
    walk = lambda place, who: say(app, f"I walk to {place}.", WALK.format(place=place, who=who))  # noqa: E731
    assert "Ren Carver" not in cast(walk("Ember Market", "<present>Mira Ashford</present>\n"))
    app.turn('/spawn "Ren Carver"')
    assert "Ren Carver" in cast(app.settle())
    live = walk("Crossing Gate", "<present>Ren Carver</present>\n")
    assert "Ren Carver" in cast(live), "back as a companion, not as somebody who lives there"
    app.turn('/remove "Ren Carver"')
    assert "Ren Carver" not in cast(app.settle())


def test_a_list_of_strangers_says_nothing(app):
    app.play_world()
    live = say(app, "I walk to the market.", WALK.format(place="Ember Market", who="<present>Somebody Else</present>\n"))
    assert "Ren Carver" in cast(live)


def test_somebody_the_narration_shows_joins_the_scene(back_at_the_gate):
    live = say(back_at_the_gate, FIND, SITS_DOWN, report("arrived", "sat down beside him, just turned the brass scale"))
    assert "Ren Carver" in cast(live)
    say(back_at_the_gate, "I ask about the salt.", "The scale tips and settles. The answer comes slow, between two carts.")
    prompt = back_at_the_gate.mock.narrator_prompts()[-1]
    assert "Ren Carver" in prompt.split("<now>")[-1]


def test_the_players_line_alone_brings_nobody(back_at_the_gate):
    live = say(back_at_the_gate, FIND, NOBODY, report("arrived", FIND))
    assert "Ren Carver" not in cast(live)


def test_somebody_who_walks_off_leaves_the_scene(app):
    app.play_world()
    gone = "Ren Carver shoulders the sack and walks off into the fog without a word."
    live = say(app, "I refuse the price.", f"{gone} The rail is wet. The queue moves up by one, and nobody looks round.",
               report("left", gone))
    assert "Ren Carver" not in cast(live)


def test_leaving_has_to_be_in_the_narration_too(app):
    app.play_world()
    live = say(app, "I wish Ren had left.", "Mira Ashford's name is chalked on the board. The queue moves up by one, and the lamps burn low along the wall.",
               report("left", "I wish Ren had left"))
    assert "Ren Carver" in cast(live)


def test_an_ordinary_turn_does_not_call_the_analyst_for_the_cast(app):
    app.play_world()
    app.mock.narrate = lambda _p: beat("Ren Carver counts sacks under his breath and marks the board. The queue moves up by one.")
    app.turn("I wait.")
    app.settle()
    assert not [r for r in app.mock.requests if "changes" in ((r["schema"] or {}).get("properties") or {})]
