"""Rewinds, takes, edits and new chats must keep the story and the player's choices together."""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_play_paths import TALK
from tests.e2e.test_time_travel import ASH, REN, play, rows
from tests.helpers.mock_model import beat

OPENING = "A bell tolls twice while someone paints the toll booth green."


def saved(app, column):
    sid = app.get("/session/live")["session_id"]
    return json.loads(rows(app, f"SELECT {column}_json FROM save_sessions WHERE session_id = ?", sid)[0][0])


def turns(app):
    return [t["turn"] for t in saved(app, "turn_log")]


def prompt_after(app, text="I wait."):
    play(app, text, "Ash drifts.")
    return app.mock.narrator_prompts()[-1]


def test_deleting_the_first_turn_keeps_the_opening(app):
    app.play_world(starting_opening=OPENING, starting_scenario="")
    first = play(app, "I look around.", "The gate is loud.")["turn_count"]
    play(app, "I sit down.", "The bench creaks.")
    app.post("/session/rewind", {"turn": first - 1})  # what the trash icon sends
    assert turns(app) == [0]
    prompt = prompt_after(app)
    assert OPENING in prompt
    assert "The gate is loud." not in prompt


def test_deleting_a_turn_after_a_numbering_gap_in_an_imported_chat(app):
    lines = [
        {"user_name": "Sam", "character_name": "Wren", "create_date": "x", "chat_metadata": {}},
        {"name": "Wren", "is_user": False, "mes": "Welcome to the mill."},
        {"name": "Sam", "is_user": True, "mes": "Hello."},
        {"name": "Wren", "is_user": False, "mes": "The wheel turns."},
        {"name": "Sam", "is_user": True, "mes": "Nice."},
        {"name": "Wren", "is_user": False, "mes": "It is old."},
    ]
    blob = "\n".join(json.dumps(line) for line in lines).encode()
    done = app.http.post("/import/chat", files={"file": ("c.jsonl", blob)})
    app.post("/load", {"session_id": done.json()["sessions"][0]["session_id"]})
    latest = play(app, "I sit by the wheel.", "Water runs under the floor.")["turn_count"]
    before = turns(app)
    assert latest - 1 not in before, "the numbering gap this test is about"
    app.post("/session/rewind", {"turn": latest - 1})
    assert turns(app) == before[:-1]


@pytest.fixture
def chosen(app):
    """Two turns, then the player switches things off and pins a line of each turn."""
    app.play_world()
    app.turns = [play(app, "I look around.", "The gate is loud.")["turn_count"],
                 play(app, "I sit down.", "The bench creaks.")["turn_count"]]
    app.post("/session/play_prefs", {"systems": {"inventory": False}, "minutes_per_turn": 7})
    app.post("/session_ui_prefs", {"inference": {"top_p": 0.42}})
    for turn, text in zip(app.turns, ("The gate is loud.", "The bench creaks.")):
        app.post("/session/pins", {"turn": turn, "role": "narrator", "text": text, "pinned": True})
    return app


def choices(app):
    ctx = saved(app, "context")
    return (ctx["systems"]["inventory"], ctx["use_inventory"], ctx["chrono"]["minutes_per_turn"],
            app.get("/session_ui_prefs")["inference"].get("top_p"), [p["turn"] for p in ctx["important"]])


@pytest.mark.parametrize("move", ["rewind", "branch"])
def test_going_back_keeps_settings_and_pins_of_the_turns_left(chosen, move):
    first, second = chosen.turns
    assert choices(chosen) == (False, False, 7, 0.42, [first, second])
    chosen.post(f"/session/{move}", {"turn": second})
    assert choices(chosen) == (False, False, 7, 0.42, [first, second])
    chosen.post(f"/session/{move}", {"turn": first})
    assert choices(chosen) == (False, False, 7, 0.42, [first]), "a pin leaves with its turn"


def test_another_take_keeps_settings_and_its_own_pins(chosen):
    first, second = chosen.turns
    chosen.mock.narrate = lambda _p: beat("The bench holds." + ASH)
    chosen.post("/turn/regenerate", {})
    chosen.settle()
    assert "The bench creaks." not in chosen.mock.narrator_prompts()[-1]
    assert choices(chosen) == (False, False, 7, 0.42, [first])
    chosen.post("/turn/draft/select", {"draft_index": 0})
    assert choices(chosen) == (False, False, 7, 0.42, [first, second])


@pytest.mark.parametrize("start, opening", [
    ({}, "Ash drifts over the crossing."),
    ({"starting_opening": OPENING, "starting_scenario": "Rain is due."}, OPENING),
    ({"starting_scenario": OPENING}, OPENING),  # older clients send one text for both
    (TALK, "blocking the gate line"),
])
def test_the_narrator_has_read_the_opening_once(app, start, opening):
    boot = app.post("/init", start)["bootstrap_turn"] if start is TALK else app.play_world(**start)["bootstrap_turn"]
    assert opening in str(boot["panels"])
    play(app, "Sorry, what was that?", "Somebody repeats it.")
    assert app.mock.narrator_prompts()[-1].count(opening) == 1
    app.post("/session/rewind", {"turn": turns(app)[-1]})
    assert prompt_after(app).count(opening) == 1


def test_a_refused_new_chat_leaves_the_open_story_alone(app):
    app.play_world()
    sid = app.post("/save")["session_id"]
    play(app, "I look around.", "The gate is loud.")
    refused = app.http.post("/init", json={**TALK, "user_character": "", "user_character_label": ""})
    assert refused.status_code == 400
    assert app.get("/session/live")["session_id"] == sid
    assert "The gate is loud." in prompt_after(app)
    ctx = saved(app, "context")
    assert ctx.get("chat_mode") != "character_dm"
    assert REN in [c["name"] for c in ctx["characters"]]


def test_a_refused_new_chat_with_nothing_open_leaves_nothing_open(app):
    app.http.post("/init", json={**TALK, "user_character": "", "user_character_label": ""})
    late = app.http.post("/turn", json={"user_input": "Hello?", "stream": False})
    assert late.status_code == 400 and "not initialized" in late.text


@pytest.fixture
def edited(app):
    app.play_world()
    app.mock.narrate = lambda _p: beat(
        "The gate groans. <Ren Carver>The word is heron.</>" + ASH, f'fact {REN} password "heron"')
    app.first = app.turn("I ask Ren for the wrong word.")["turn_count"]
    app.settle()
    play(app, "I nod.", "Ren nods back.")
    return app


def test_an_older_reply_is_edited_where_the_narrator_reads_it(edited):
    edited.post("/turn/patch_latest", {
        "turn": edited.first, "narration_text": "The gate groans. Ren says the word is osprey.",
    })
    prompt = prompt_after(edited)
    history = prompt[prompt.index("<history>"):]
    assert "word is osprey" in history
    assert "The word is heron" not in prompt
    quote = rows(edited, "SELECT content FROM events WHERE type = 'turn' AND turn_number = ?", edited.first)[0][0]
    assert "osprey" in quote and "wrong word" in quote
    assert "ledger" not in str(saved(edited, "turn_log")[1]["panels"])


def test_an_older_line_of_the_player_is_edited_where_the_narrator_reads_it(edited):
    edited.post("/turn/patch_latest", {"turn": edited.first, "user_input": "I ask Ren for the right word."})
    prompt = prompt_after(edited)
    assert "the right word" in prompt and "the wrong word" not in prompt
    assert "The word is heron" in prompt
    quote = rows(edited, "SELECT content FROM events WHERE type = 'turn' AND turn_number = ?", edited.first)[0][0]
    assert "right word" in quote and "heron" in quote
    edited.post("/session/rewind", {"turn": edited.first})
    assert "the wrong word" not in prompt_after(edited)


def test_search_and_timeline_follow_the_take_on_screen(app):
    app.play_world()
    sid = app.post("/save")["session_id"]
    play(app, "I look around.", "A walrus blocks the gate.")
    app.mock.narrate = lambda _p: beat("A pelican blocks the gate." + ASH)
    app.post("/turn/regenerate", {})
    app.settle()

    def indexed():
        return str(rows(app, "SELECT * FROM session_turns WHERE session_id = ?", sid))

    assert "pelican" in indexed() and "walrus" not in indexed()
    app.post("/turn/draft/select", {"draft_index": 0})
    assert "walrus" in indexed() and "pelican" not in indexed()


def test_renaming_the_open_story_sticks(app):
    app.play_world()
    sid = app.post("/save")["session_id"]
    assert app.http.patch(f"/sessions/{sid}", json={"label": "My Saga"}).status_code == 200
    play(app, "I look around.", "The gate is loud.")
    assert next(s for s in app.get("/sessions")["sessions"] if s["session_id"] == sid)["label"] == "My Saga"
