"""A storyline in the running app: it grows, a scene changes it, and the past stays the past."""

from __future__ import annotations

import json
import sqlite3
import time

import pytest

ROAD = "The unpaid convoy"
IDLE = "Hired guards sit idle along the wall."


def _tell(prompt):
    return [
        {"n": n, "did": f"Deed {n} of {prompt.splitlines()[0][18:]}", "signs": IDLE, "lost": []}
        for n in range(1, prompt.count("\n   Now: ") + 1)
    ]


def rows(app):
    """Every storyline row of the chat that is open, as the database has it."""
    sid = app.settle()["session_id"]
    conn = sqlite3.connect(app.data / "saves" / "engine.db", timeout=10)
    try:
        context = json.loads(conn.execute("SELECT context_json FROM save_sessions WHERE session_id = ?", (sid,)).fetchone()[0])
        mine = context["memory_event_id"]
        return conn.execute(
            "SELECT turn_number, extractions_json, witnesses_json FROM events WHERE type = 'storyline' AND session_id = ? ORDER BY id", (mine,)
        ).fetchall()
    finally:
        conn.close()


def lines(app):
    app.settle()
    return {r["n"]: r for r in app.get("/session/storylines")["storylines"]}


def play(app, text, prose="Ash drifts over the counter while Ren Carver counts the crates again.", changes=()):
    from tests.helpers.mock_model import beat

    app.mock.narrate = lambda _p: beat(prose + " The lantern sways over the gate while the last carts roll on, and the ash keeps falling, slow and grey.")
    app.mock.changes = lambda _p: list(changes)
    turn = app.turn(text)
    assert not turn.get("error"), turn
    app.settle()
    app.mock.changes = lambda _p: []
    return turn


def quiet(app):
    """The work behind the turn is over when nothing is written any more."""
    last, same = None, 0
    deadline = time.time() + 10
    while same < 4 and time.time() < deadline:
        now = rows(app)
        same = same + 1 if now == last else 0
        last = now
        time.sleep(0.1)
    return last


def prompt(app):
    return app.mock.narrator_prompts()[-1]


@pytest.fixture
def story(app):
    """It begins and grows while time passes behind turns 2 and 3, and the reply of turn 5 makes it better.

    ``at[n]`` is everything up to turn n: its reply and what the player did after it.
    """
    app.mock.storylines = _tell
    app.play_world()
    app.sid = app.post("/save")["session_id"]
    # Nothing by chance: it always gets worse, and nothing new begins.
    for knob, value in (("storylines.luck", 1), ("storylines.grow", False)):
        app.post("/settings/prompt_overrides", {"knob": knob, "value": value})
    play(app, "I help Ren stack the crates.")
    app.turn("/pass 3d")
    play(app, "I come back to the counter.")
    app.turn("/pass 3d")
    play(app, "I look at the carts.")
    play(
        app, "I ask Ren to hear the captain out.", "Ren nods at last and agrees to hear the captain tomorrow.",
        [{"type": "storyline", "storyline": "unpaid_convoy", "effect": "better", "evidence": "agrees to hear the captain tomorrow", "outcome": None, "confidence": 0.9}],
    )
    whole = quiet(app)
    app.at = {n: [r for r in whole if r[0] <= n] for n in (2, 3, 4, 5)}
    return app


def kinds(found):
    return [json.loads(r[1])["what"] for r in found]


def test_it_grows_and_shows(story):
    assert [kinds(story.at[t]) for t in (2, 3, 4, 5)] == [
        ["begin", "start"], ["begin", "start", "move"], ["begin", "start", "move"], ["begin", "start", "move", "touch"],
    ]
    assert lines(story)[1] == {
        "n": 1, "id": "unpaid_convoy", "title": ROAD, "stage": "Signs", "status": "running", "changing": False, "signs": IDLE,
    }
    assert f"- {IDLE}" in prompt(story)
    assert "her people are running out of patience" not in prompt(story), "Ren is no part of it"
    analyst = [r["prompt"] for r in story.mock.requests if "OPEN STORYLINES" in r["prompt"]]
    assert "- unpaid_convoy: The unpaid convoy." in analyst[-1]
    story.turn("/storyline end 1 The Guild paid the fee.")
    play(story, "I wait.")
    assert "The Guild paid the fee." in prompt(story) and lines(story)[1]["status"] == "over"


def test_rewinds_branches_and_copies(story):
    at = story.at
    story.post("/session/branch", {"turn": 4, "label": "What if"})
    assert quiet(story) == at[4]
    branch = story.get("/session/live")["session_id"]
    story.turn("/storyline end 1 They burned the wagons.")
    play(story, "I walk to the gate.")
    burned = quiet(story)
    assert lines(story)[1]["signs"] == "They burned the wagons."
    story.post("/session/rewind", {"turn": 2})
    assert quiet(story) == at[2], "a branch can go back past its own fork"

    story.post("/load", {"session_id": story.sid})
    assert quiet(story) == at[5], "the first story never noticed"
    exported = story.get(f"/export/{story.sid}")
    copy = story.post("/import", {"session_data": exported})["session_id"]
    story.post("/load", {"session_id": copy})
    assert quiet(story) == at[5]
    for turn in (4, 2):
        story.post("/session/rewind", {"turn": turn})
        assert quiet(story) == at[turn]

    story.post("/load", {"session_id": story.sid})
    story.post("/session/rewind", {"turn": 2})
    assert quiet(story) == at[2]
    assert IDLE not in prompt_after(story, "I look around."), "the narrator does not know the future"
    assert story.http.delete(f"/sessions/{story.sid}").status_code == 200
    story.post("/load", {"session_id": branch})
    assert len(quiet(story)) < len(burned)


def prompt_after(app, text):
    play(app, text)
    return prompt(app)


def test_each_draft_has_its_own_storylines(story):
    story.turn("/storyline end 1 The Guild paid the fee.")
    first = quiet(story)
    assert kinds(first) == ["begin", "start", "move", "touch", "end"]

    story.post("/turn/regenerate", {})
    story.settle()
    second = quiet(story)
    assert kinds(second) == ["begin", "start", "move"], "a new take starts before the reply, and before the ending"
    story.turn("/storyline pause 1")
    second = quiet(story)

    for index, wanted in ((0, first), (1, second), (1, second), (0, first)):
        story.post("/turn/draft/select", {"draft_index": index})
        assert quiet(story) == wanted, f"draft {index}"
    assert lines(story)[1]["status"] == "over"

    story.restart(hard=True)
    story.post("/load", {"session_id": story.sid})
    assert quiet(story) == first
    story.post("/turn/draft/select", {"draft_index": 1})
    assert quiet(story) == second and lines(story)[1]["status"] == "paused"

    # A branch and an import take the drafts along.
    story.post("/session/branch", {"turn": 5, "label": "Both drafts"})
    assert quiet(story) == second
    story.post("/turn/draft/select", {"draft_index": 0})
    assert quiet(story) == first
    story.post("/load", {"session_id": story.sid})
    assert quiet(story) == second


def test_a_failed_new_take_brings_everything_back(story):
    story.turn("/storyline end 1 The Guild paid the fee.")
    before = quiet(story)
    story.mock.fault = "error"
    assert "error" in story.http.post("/turn/regenerate", json={}).text.lower()
    story.mock.fault = None
    story.settle()
    assert quiet(story) == before


def test_a_rewind_keeps_what_the_player_did_after_that_reply(story):
    story.turn("/storyline pause 1")
    paused = quiet(story)
    play(story, "I wait.")
    play(story, "I wait some more.")
    story.post("/session/rewind", {"turn": 5})
    assert quiet(story) == paused
    assert lines(story)[1]["status"] == "paused"


def test_the_panel_can_change_it(story):
    assert story.http.post("/session/storylines", json={"what": "push", "words": "9"}).status_code == 400
    said = story.post("/session/storylines", {"what": "push", "words": "1"})
    assert said["said"].startswith(f"{ROAD} moves to Open")
    assert lines(story)[1]["changing"] and lines(story)[1]["stage"] == "Open"
    play(story, "I walk on.")
    assert not lines(story)[1]["changing"] and lines(story)[1]["stage"] == "Open"
    story.post("/session/play_prefs", {"offscreen_enabled": False})
    story.turn("/pass 9d")
    play(story, "I sleep.")
    assert lines(story)[1]["stage"] == "Open", "the player's switch stops time for it"


def test_two_chats_in_one_world_stay_apart(story):
    story.post("/turn/patch_latest", {"narration_text": "Ren shrugs and goes back to the crates."})
    assert quiet(story) == story.at[5], "editing the words changes nothing that happened"

    story.play_world()
    other = story.post("/save")["session_id"]
    assert other != story.sid and not lines(story)
    play(story, "I look at the gate.")
    story.turn("/storyline start The unpaid convoy")
    story.turn("/storyline end 1 Nobody was ever robbed here.")
    assert kinds(quiet(story)) == ["begin", "start", "end"]

    story.post("/load", {"session_id": story.sid})
    assert quiet(story) == story.at[5]
    assert "Nobody was ever robbed" not in prompt_after(story, "I look at the gate.")
    story.post("/load", {"session_id": other})
    assert lines(story)[1]["signs"] == "Nobody was ever robbed here."
