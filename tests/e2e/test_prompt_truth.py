"""What the narrator and the analyst are told has to be true for the turn they are told it in."""

from __future__ import annotations

import re

from tests.helpers.mock_model import beat

TALK = (
    "Ren Carver looks up from the scale and wipes the brass with a sleeve while the queue shuffles up by one "
    "behind the glass, and somewhere a bell counts the hour.\n<Ren Carver>Four a sack. You taking two?</Ren Carver>"
)
DUSK = (
    "The light goes out of the ash by degrees. The scribes pack their stamps away, the queue thins to nobody, and by "
    "nightfall only the lamp over the gate is left, swinging on its hook. Night has fallen. Three hours have passed."
)
TWIST = "Brandt staged the rim ambush"


def _say(app, line, prose=TALK, *ledger):
    app.mock.narrate = lambda _prompt: beat(prose, *ledger)
    reply = app.turn(line)
    app.settle()
    return reply


def _prompt(app):
    return app.mock.narrator_prompts()[-1]


def _analyst(app):
    return next(r for r in reversed(app.mock.requests) if "state extraction analyst" in r["system"])


def test_a_guessed_secret_is_not_learned(app):
    app.play_world()
    app.mock.changes = lambda _prompt: [
        {"type": "secret_discover", "secret_id": f"s{n}", "entity": "Jordan Reed", "confidence": 0.95} for n in (4, 1, 2)
    ]
    _say(app, "I ask Ren whether he owes anybody a debt.")
    asked = _analyst(app)
    assert "SECRETS THE PLAYER KNOWS" not in asked["prompt"]
    assert TWIST not in asked["prompt"]
    assert '"secret_discover"' not in str(asked["schema"]).replace("'", '"')
    _say(app, "I pay him.", TALK, 'secret Jordan Reed s1', 'secret Jordan Reed s4')
    _say(app, "I wait.")
    assert "Known secrets" not in _prompt(app)
    assert TWIST not in _prompt(app)


def test_a_line_without_quotation_marks_can_be_speech(app):
    app.play_world()
    _say(app, "Hey Ren, how much for two sacks?")
    assert "was said aloud, and the people here can answer it" in _prompt(app)
    assert "did not speak aloud" not in _prompt(app)
    _say(app, "*I lean on the counter.*")
    assert "did not speak aloud" in _prompt(app)
    _say(app, '"Two sacks." I count out the coin.')
    assert 'already spoke "Two sacks."' in _prompt(app)
    assert "no quotation marks" not in _prompt(app)


def test_the_clock_follows_a_wait_and_a_retry_takes_it_back(app):
    app.play_world()
    _say(app, "I nod at Ren.")
    before = app.turn("I count my coin.")["chrono"]
    app.settle()
    reply = _say(app, "I wait here until nightfall.", DUSK, "time evening")
    after, told = reply["chrono"], str(reply["panels"])
    assert "does not pass hours" not in _prompt(app)
    assert "Night has fallen" in told
    assert (after["day"], after["minutes"] > before["minutes"]) == (before["day"], True)
    app.mock.narrate = lambda _prompt: beat(TALK)
    again = app.http.post("/turn/regenerate", json={"stream": False}).json()
    app.settle()
    assert again["chrono"]["minutes"] == before["minutes"]
    _say(app, "I wait here until nightfall.", DUSK, "time evening")
    morning = _say(app, "I sleep on the bench until morning.", TALK, "time morning")["chrono"]
    assert morning["day"] == before["day"] + 1
    # The line is not replayed, and copied anyway it changes nothing.
    same = _say(app, "I stretch.", TALK, "time morning")["chrono"]
    assert not re.search(r"^time ", _prompt(app), re.M)
    assert same["day"] == morning["day"]


def test_no_story_is_told_about_the_demo_character(app):
    app.play_world()
    _say(app, "I look around.")
    system = next(r for r in app.mock.requests if r["kind"] == "narration")["system"]
    rules = system[system.index("<output_contract>"):]
    app.post("/init", {
        "world": "ashfall_crossing", "characters": [], "user_character": "jordan_reed", "persona_id": "jordan_reed",
        "chat_mode": "character_dm", "target_character_id": "mira_ashford", "target_world_id": "ashfall_crossing",
        "scene": "Open scene", "play_profile": "adaptive",
    })
    _say(app, "Hello Mira.", "Mira Ashford turns the coin over on the table and does not answer at once. Rain ticks on the shutter.")
    system = [r for r in app.mock.requests if r["kind"] == "narration"][-1]["system"]
    assert "Ren Carver" not in system[system.index("<output_contract>"):]
    assert 'alias "the locksmith"' not in rules


def test_being_alone_is_allowed(app):
    app.play_world()
    _say(app, "I nod at Ren.")
    app.http.post("/turn", json={"user_input": '/remove "Ren Carver"', "stream": False})
    app.settle()
    _say(app, "I lean on the wall and close my eyes.", DUSK)
    block = re.search(r"<solo_scene>.*?</solo_scene>", _prompt(app), re.S).group(0)
    assert "It may stay that way" in block
    assert "Ren Carver is no longer here" in block
    # Kesh works here, so one line says he may be around. This one must not take that back.
    assert "Guild Officer Kesh" in _prompt(app)
    assert "unless they join with a <present> line first" in block
    assert "Kesh" not in block
