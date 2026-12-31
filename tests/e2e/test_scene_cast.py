"""Who is in the scene follows the finished narration, not the player's line."""

from __future__ import annotations

import pytest

from tests.helpers.mock_model import beat

WALK = (
    "<scene_update>{place}</scene_update>\n{who}The lane runs down through wet ash and the fog closes "
    "behind the last cart. Vendors call their prices to nobody, and the lamps burn low along the wall."
)
WALKS_OFF = (
    "Ren Carver picked up the handcart and walked off down the lane without a word. The queue shuffles up "
    "by one, and the scribes keep stamping chits behind the glass."
)
LULL = (  # a reply shorter than a beat is refused, and then the turn proves nothing
    "The fog holds low over the lane, a gull drops onto the rail to watch the carts, and somewhere behind "
    "the wall a bell counts the hour for nobody in particular."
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
    app.mock.narrate = lambda _p: beat(f"{narration} {LULL}")
    app.mock.changes = lambda _p: changes or []
    assert "error" not in app.turn(line)
    return app.settle()


@pytest.fixture
def ren_walked_off(app):
    app.play_world()
    live = say(app, "I count my coins.", WALKS_OFF, report("left", "Ren Carver picked up the handcart and walked off"))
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


@pytest.mark.parametrize("listed", ["Somebody Else", "Guild Officer Kesh"])
def test_a_list_without_anybody_who_can_travel_says_nothing(app, listed):
    app.play_world()
    live = say(app, "I walk to the market.", WALK.format(place="Ember Market", who=f"<present>{listed}</present>\n"))
    assert "Guild Officer Kesh" not in cast(live)
    assert "Ren Carver" in cast(live)


@pytest.mark.parametrize("listed", ["Mira Ashford", "none"])
def test_a_companion_who_speaks_after_the_move_came_along(app, listed):
    app.play_world()
    who = f"<present>{listed}</present>\n<Ren Carver>Mind the ruts, friend.</Ren Carver>\n"
    assert "Ren Carver" in cast(say(app, "I walk to the market.", WALK.format(place="Ember Market", who=who)))


def test_somebody_the_player_removed_stays_out(app):
    app.play_world()
    app.turn('/remove "Ren Carver"')
    shown = "Ren Carver counts the sacks beside the cart. The queue moves up by one and the scribes keep stamping."
    pronoun = report("arrived", "sat down beside him, just turned the brass scale")
    marked = "<present>Ren Carver</present>\n<present>Guild Officer Kesh</present>\n" + shown
    assert "Ren Carver" not in cast(say(app, "I wait.", SITS_DOWN, pronoun))
    assert "Ren Carver" not in cast(say(app, "I wait.", marked))
    assert "Ren Carver" in cast(say(app, "I call Ren over.", marked)), "the player asked"


def told(app) -> str:
    """What the narrator heard about people of this place who are not on stage."""
    say(app, "I look around.", LULL)
    now = app.mock.narrator_prompts()[-1].split("<now>\n")[-1].split("</now>")[0]
    return now.split("Not in the scene, but found at")[1].split("You decide")[0] if "Not in the scene, but" in now else ""


REN_HERE = "<present>Ren Carver</present>\n"


def test_a_companion_waits_where_you_left_them(app):
    app.play_world()
    walk = lambda place, who=ALONE: cast(say(app, f"I walk to {place}.", WALK.format(place=place, who=who)))  # noqa: E731
    assert "Ren Carver" not in walk("Ember Market")
    assert "Ren Carver" not in told(app), "their card says they live here, but they were left at the gate"
    assert "Ren Carver" not in walk("Crossing Gate"), "the narrator says nobody is there"
    assert "Ren Carver" in told(app), "left here"
    walk("Ember Market")
    assert "Ren Carver" in walk("Crossing Gate", REN_HERE), "met again"
    assert "Ren Carver" in walk("Ember Market", ""), "a companion again"


def test_only_the_people_the_player_chose_are_there_at_the_start(app):
    app.play_world()
    assert cast(say(app, "I look around.", LULL)) == {"Jordan Reed", "Ren Carver"}
    prompt = app.mock.narrator_prompts()[0]
    assert "Guild Officer Kesh" in prompt.split("<now>\n")[-1].split("You decide")[0] and "Arrival already" not in prompt


@pytest.mark.parametrize("listed", ["", ALONE, "<present>Mira Ashford</present>\n"])
def test_somebody_met_on_arrival_keeps_their_first_words(app, listed):
    app.play_world()
    speech = "<Mira Ashford>Mind the step, stranger.</Mira Ashford>\n"
    app.mock.narrate = lambda _p: beat(WALK.format(place="Ember Market", who=listed + speech))
    assert "Mind the step, stranger." in app.turn("I walk down the lane.")["narration_text"]
    assert "Mira Ashford" in cast(app.settle())


def test_the_narrator_can_bring_in_a_local_later(app):
    app.play_world()
    line = "<Guild Officer Kesh>Papers out before the line.</Guild Officer Kesh>\n"
    app.mock.narrate = lambda _p: beat(line + LULL)
    assert "Papers out before the line." in app.turn("I knock on the booth.")["narration_text"]
    assert cast(app.settle()) == {"Jordan Reed", "Ren Carver", "Guild Officer Kesh"}
    stranger = "<Tamsin Roake>I was never here.</Tamsin Roake>\n"
    app.mock.narrate = lambda _p: beat(stranger + LULL)
    assert "never here" not in app.turn("I wait.")["narration_text"], "nobody said she could be met here"
    assert "Tamsin Roake" not in cast(app.settle())


def test_somebody_the_narration_shows_joins_the_scene(ren_walked_off):
    live = say(ren_walked_off, FIND, SITS_DOWN, report("arrived", "sat down beside him, just turned the brass scale"))
    assert "Ren Carver" in cast(live)
    say(ren_walked_off, "I ask about the salt.", "The scale tips and settles. The answer comes slow, between two carts.")
    prompt = ren_walked_off.mock.narrator_prompts()[-1]
    assert "Ren Carver" in prompt.split("<now>\n")[-1]


def test_the_players_line_alone_brings_nobody(ren_walked_off):
    live = say(ren_walked_off, FIND, NOBODY, report("arrived", FIND))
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
    say(app, "I look around.", "The queue shuffles.")
    app.mock.requests.clear()
    say(app, "I wait.", "Ren Carver counts sacks under his breath and marks the board. The queue moves up by one.")
    assert not [r for r in app.mock.requests if "changes" in ((r["schema"] or {}).get("properties") or {})]


def test_regenerate_and_rewind_put_people_back(app):
    app.play_world()
    assert "Ren Carver" in cast(say(app, "I wait.", "The queue shuffles up by one."))
    assert "Ren Carver" not in cast(say(app, "I walk to the market.", WALK.format(place="Ember Market", who=ALONE)))
    app.mock.narrate = lambda _p: beat(WALK.format(place="Ember Market", who="<present>Ren Carver</present>\n"))
    app.post("/turn/regenerate", {})
    assert "Ren Carver" in cast(app.settle()), "the new take brought them along"
    app.turn('/remove "Ren Carver"')
    assert "Ren Carver" not in cast(app.settle())
    app.post("/session/rewind", {"turn": 2})  # the opening is turn 1
    live = app.settle()
    assert live["scene"] == "Crossing Gate" and "Ren Carver" in cast(live)
    assert "Ren Carver" in cast(say(app, "I walk to the market.", WALK.format(place="Ember Market", who="")))


def test_somebody_spawned_waits_too_and_is_in_one_place(app):
    app.play_world()
    walk = lambda place: cast(say(app, f"I walk to {place}.", WALK.format(place=place, who=ALONE)))  # noqa: E731
    app.turn('/spawn "Mira Ashford"')
    assert "Mira Ashford" in cast(app.settle())
    walk("Ember Market")
    assert "Mira Ashford" not in told(app), "their card says they work here, but they were left at the gate"
    walk("Crossing Gate")
    assert "Mira Ashford" in told(app)


def test_the_dead_do_not_wait_where_they_died(app):
    app.play_world()
    app.turn("/dead Ren Carver")
    walk = lambda place, who=ALONE: cast(say(app, f"I walk to {place}.", WALK.format(place=place, who=who)))  # noqa: E731
    walk("Ember Market")
    for _ in range(4):
        say(app, "I wait.", "The stalls close one by one.")
    named = "<present>Ren Carver</present>\n"
    assert "Ren Carver" not in walk("Crossing Gate", named)
    sid = app.get("/session/live")["session_id"]
    app.restart()
    app.post("/load", {"session_id": sid})
    shows = report("arrived", "Ren Carver picked up the handcart")
    assert "Ren Carver" not in cast(say(app, "I call for Ren Carver.", WALKS_OFF, shows))

    live = app.turn("/spawn Ren Carver")
    ren = next(c for c in live["characters"] if c["name"] == "Ren Carver")
    assert ren["state"]["stats"]["hp"] == ren["state"]["stats"]["max_hp"]
    assert "Incapacitated" not in ren["state"]["conditions"]


def test_somebody_spawned_is_not_reported_at_the_place_they_left(app):
    app.play_world()
    say(app, "I walk to the market alone.", WALK.format(place="Ember Market", who=ALONE),
        [{"type": "attribute", "entity": "Ren Carver", "attribute": "location.current", "new_value": "Crossing Gate",
          "confidence": 0.9}])
    app.turn('/spawn "Ren Carver"')
    say(app, "I nod to Ren.", LULL)
    told = [r["prompt"] for r in app.mock.requests if r["kind"] == "narration"][-1]
    assert "Ren Carver is here now, no longer at Crossing Gate." in told
    assert "Ren Carver is currently in" not in told


def test_the_narrator_is_told_where_somebody_was_left(app):
    app.play_world()
    say(app, "I tell Ren to wait and walk to the market.", WALK.format(place="Ember Market", who=ALONE))
    say(app, "I walk back to the gate and find Ren.", WALK.format(place="Crossing Gate", who=""))
    asked = [r for r in app.mock.requests if r["kind"] == "narration"][-1]
    told = asked["prompt"]
    assert "Ren Carver — Not in this scene. Last known place: Crossing Gate" in told
    assert "may be met there" in asked["system"]
