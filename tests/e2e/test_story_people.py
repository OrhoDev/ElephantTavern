"""Somebody the narrator made up: listed, kept as a character, met in a scene, and rewound."""

from __future__ import annotations

import time

from tests.e2e.conftest import MODEL
from tests.helpers.mock_model import beat

PIKE = (
    "Sacristan Pike limps out of the chapel door with a ledger under one arm and counts the crates "
    "twice, lips moving. The lantern sways over the gate while the last carts roll through, and "
    "the ash keeps falling on the rail between them, slow and grey."
)
FACT = 'fact "Sacristan Pike" job "runs the chapel freight"'


def _people(app):
    """Sorting follows the analyst, which skips turns on a local model. So the story plays on."""
    for _turn in range(4):
        app.turn("I ask Ren what scares him.")
        app.settle()
        deadline = time.time() + 1.5
        while time.time() < deadline:
            people = app.get("/session/people")["people"]
            if people:
                return people
            time.sleep(0.1)
    raise AssertionError("nobody was sorted")


def _names(app):
    return [c["name"] for c in app.get("/session/live")["characters"]]


def _pike(prompt):
    names = prompt.split("</names>")[0].splitlines()[1:]
    return [{"n": int(n.split(".")[0]), "looks": "limps", "manner": "counts twice", "wants": ""} for n in names if "Pike" in n]


def test_a_made_up_person_can_become_a_character(app):
    app.play_world()
    app.post("/settings/models/architect", {"assignments": [{"provider": "ollama", "model": MODEL, "max_tokens": 900, "temperature": 0.0}]})
    app.mock.people = _pike
    app.mock.card = {"personality": "Exact and sour.", "speaking_style": "Counts out loud."}
    app.mock.narrate = lambda _p: beat(PIKE, FACT)
    app.turn("I watch the chapel door.")
    app.settle()
    app.mock.narrate = lambda _p: beat(PIKE.replace("Sacristan Pike", "A loader"), 'fact Ren Carver fear "dogs"')
    (person,) = _people(app)
    assert person["facts"] == {"job": "runs the chapel freight", "looks": "limps", "manner": "counts twice"}

    app.turn("I ask Ren about Sacristan Pike.")
    app.settle()
    prompt = app.mock.narrator_prompts()[-1]
    line = next(row for row in prompt.split("<story_people>")[1].splitlines() if "Pike" in row)
    assert "job: runs the chapel freight" in line and "manner: counts twice" in line
    assert "Sacristan Pike" not in _names(app), "being listed puts nobody in the scene"

    kept = app.post(f"/session/people/{person['id']}/keep")
    assert kept["name"] == "Sacristan Pike"
    assert "Sacristan Pike" not in _names(app), "nor does being kept"
    brief = next(r["prompt"] for r in reversed(app.mock.requests) if "Write the character" in r["prompt"])
    assert "limps out of the chapel door" in brief

    sid = app.post("/save")["session_id"]
    app.restart()
    app.post("/load", {"session_id": sid})
    app.mock.narrate = lambda _p: "<present>Ren Carver</present>\n<present>Sacristan Pike</present>\n" + beat(PIKE)
    app.turn("I call Pike over.")
    app.settle()
    assert "Sacristan Pike" in _names(app)
    app.mock.narrate = lambda _p: beat()
    app.turn("I greet Pike.")
    prompt = app.mock.narrator_prompts()[-1]
    assert "Counts out loud." in prompt and "<story_people>" not in prompt, "the whole card, once"

    app.settle()
    app.post("/session/rewind", {"turn": 0})
    assert app.get("/session/people")["people"] == []
