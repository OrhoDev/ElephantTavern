"""Branches, imports, rewinds, edits and reopening must not lose or mix up a story.

Each of these once damaged a save: a branch wrote into its parent, a rewind left the
future behind, or a change was gone after quitting.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from tests.helpers.mock_model import beat

JORDAN, REN = "Jordan Reed", "Ren Carver"
ASH = " The lantern sways over the gate while the last carts roll through, and the ash keeps falling, slow and grey."


def play(app, text, prose, *ledger):
    app.mock.narrate = lambda _p: beat(prose + ASH, *ledger)
    turn = app.turn(text)
    assert not turn.get("error"), turn
    app.settle()
    return turn


def state(app):
    """What the story is right now, as the player and the narrator would see it."""
    live = app.settle()
    ledger = live["ledger"]
    return {
        "turn": live["turn_count"],
        "minutes": live["chrono"].get("minutes"),
        "cards": sorted((c["label"], c["material"], c["holder"]) for c in ledger["cards"]),
        "bonds": sorted((r["subject"], r["predicate"], r["object"]) for r in ledger["relations"]),
        "facts": sorted((k["entity"], k["topic"], k["value"]) for k in ledger["knowledge"]),
        "promises": sorted((p["who"], p["what"], p["status"]) for p in ledger.get("commitments") or []),
        "cast": {
            c["name"]: (
                sorted(i.get("name") or i["id"] for i in (c.get("state") or {}).get("inventory") or []),
                ((c.get("state") or {}).get("stats") or {}).get("hp"),
            )
            for c in live["characters"]
        },
    }


def next_prompt(app, text="I wait."):
    play(app, text, "Ash drifts.")
    return app.mock.narrator_prompts()[-1]


def rows(app, sql, *args):
    conn = sqlite3.connect(app.data / "saves" / "engine.db", timeout=10)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def reopen(app, *, hard=False):
    sid = app.get("/session/live")["session_id"]
    app.restart(hard=hard)
    app.post("/load", {"session_id": sid})
    return state(app)


@pytest.fixture
def story(app):
    """Four played turns (2-5) in which every kind of fact changes at least once."""
    app.play_world()
    app.sid = app.post("/save")["session_id"]
    app.at = {}
    for text, prose, *ledger in (
        ("I hand Ren my silver compass and bury the obsidian tablet under the willow.",
         "Ren Carver pockets the silver compass while Jordan buries the obsidian tablet under the willow.",
         f'item {REN} "silver compass" take'),
        ("I tell Ren the vault code is heron and that I trust him.",
         "Ren repeats the vault code, heron. He trusts Jordan Reed now.",
         f'fact {REN} vault_code "heron"', f"rel {REN} {JORDAN} trusts"),
        ("I promise Ren I will guard the gate. The vault code is now raven.",
         "I will guard the gate, Jordan says. Ren repeats the vault code, raven.",
         f'promise {JORDAN} {REN} "guard the gate"', f'fact {REN} vault_code "raven"'),
        ("I ask for the silver compass back. The vault code is now falcon.",
         "Ren hands the silver compass back to Jordan Reed, who takes the silver compass. "
         "The vault code is falcon. Ren resents Jordan Reed.",
         f'item {REN} "silver compass" drop', f'item {JORDAN} "silver compass" take',
         f'fact {REN} vault_code "falcon"', f"rel {REN} {JORDAN} resents"),
    ):
        turn = play(app, text, prose, *ledger)
        app.at[turn["turn_count"]] = state(app)
    assert sorted(app.at) == [2, 3, 4, 5]
    return app


def test_a_branch_remembers_the_past_and_never_touches_the_parent(story):
    story.post("/session/branch", {"turn": 4, "label": "What if"})
    assert state(story) == story.at[4]
    prompt = next_prompt(story, "Where did I bury the obsidian tablet?")
    assert "under the willow" in prompt

    # Everything that restores a snapshot, inside the branch.
    story.mock.narrate = lambda _p: beat("Ren only shrugs." + ASH, f'fact {REN} vault_code "wren"')
    story.post("/turn/regenerate", {})
    story.settle()
    story.post("/turn/draft/select", {"draft_index": 0})
    story.settle()
    for turn in (3, 2):
        story.post("/session/rewind", {"turn": turn})
        assert state(story) == story.at[turn], "the branch can rewind past its own fork"

    branch = story.get("/session/live")["session_id"]
    story.post("/load", {"session_id": story.sid})
    assert state(story) == story.at[5]
    assert "Silver Compass" in next_prompt(story)

    assert story.http.delete(f"/sessions/{story.sid}").status_code == 200
    story.post("/load", {"session_id": branch})
    assert state(story) == story.at[2]


def test_an_import_is_its_own_story(story):
    exported = story.get(f"/export/{story.sid}")
    copy = story.post("/import", {"session_data": exported})["session_id"]
    story.post("/load", {"session_id": copy})
    assert state(story) == story.at[5]
    assert "Silver Compass" in next_prompt(story)
    story.post("/session/rewind", {"turn": 3})
    assert state(story) == story.at[3]

    story.post("/load", {"session_id": story.sid})
    assert state(story) == story.at[5]
    # Restoring a backup over the original works the same way.
    story.post("/import", {"session_data": exported, "overwrite": True})
    story.post("/load", {"session_id": story.sid})
    story.post("/session/rewind", {"turn": 4})
    assert state(story) == story.at[4]


def test_a_rewind_is_exactly_that_turn_and_survives_quitting(story):
    story.post("/session/rewind", {"turn": 4})
    assert state(story) == story.at[4]
    assert reopen(story) == story.at[4]
    prompt = next_prompt(story)
    assert prompt.count("I will guard the gate, Jordan says.") == 1, "the last turn is shown once"
    assert "falcon" not in prompt

    story.post("/session/rewind", {"turn": 0})
    start = state(story)
    assert (start["cards"], start["bonds"], start["facts"], start["promises"]) == ([], [], [], [])


def test_rewinding_to_a_turn_too_old_for_a_snapshot(story):
    story.stop()
    conn = sqlite3.connect(story.data / "saves" / "engine.db")
    (raw,) = conn.execute("SELECT turn_log_json FROM save_sessions WHERE session_id = ?", (story.sid,)).fetchone()
    log = json.loads(raw)
    for entry in log[:-1]:
        entry.pop("_runtime", None)
    conn.execute("UPDATE save_sessions SET turn_log_json = ? WHERE session_id = ?", (json.dumps(log), story.sid))
    conn.commit()
    conn.close()
    story.start()
    story.post("/load", {"session_id": story.sid})
    story.post("/session/rewind", {"turn": 3})
    assert state(story) == story.at[3]


def test_regenerating_keeps_what_was_promised_the_turn_before(story):
    story.post("/session/rewind", {"turn": 4})
    play(story, "We talk.", "They talk about ash.")
    story.mock.narrate = lambda _p: beat("They talk about rain." + ASH)
    story.post("/turn/regenerate", {})
    assert state(story)["promises"] == story.at[4]["promises"] != []


def test_flipping_between_takes_gives_each_take_its_own_facts(story):
    story.mock.narrate = lambda _p: beat("Nothing happens at all." + ASH)
    story.post("/turn/regenerate", {})
    second = state(story)
    assert second["cards"] == story.at[4]["cards"]
    story.post("/turn/draft/select", {"draft_index": 0})
    assert state(story) == story.at[5]
    story.post("/turn/draft/select", {"draft_index": 1})
    assert state(story) == second
    assert reopen(story) == second


def test_a_nickname_does_not_become_an_item(app):
    app.play_world()
    turn = play(app, "Folk call Ren the locksmith.", "Ren Carver is the locksmith here.",
                f'fact {REN} alias "the locksmith"')
    before = state(app)
    play(app, "We wait.", "Nothing happens.")
    app.post("/session/rewind", {"turn": turn["turn_count"]})
    assert state(app) == before
    assert before["cards"] == []


def test_a_failed_regenerate_keeps_the_quote(story):
    quotes = "SELECT content FROM events WHERE type = 'turn' ORDER BY turn_number"
    before = rows(story, quotes)
    story.mock.fault = "error"
    story.http.post("/turn/regenerate", json={})
    assert rows(story, quotes) == before


def test_hand_edits_survive_quitting(story):
    story.get("/session/live")
    story.post("/session/play_prefs", {"weather": "hail"})  # once a 500 after any poll
    story.post("/context/patch_character", {"name": JORDAN, "hp": 41})
    story.post("/god/edit", {"ops": [{"op": "time", "minutes": 300}]})
    edited = state(story)
    assert edited["cast"][JORDAN][1] == 41
    assert edited["minutes"] == (story.at[5]["minutes"] + 300) % 1440
    assert reopen(story) == edited


def test_the_narrator_reads_the_text_the_player_edited(story):
    story.get("/session/live")
    story.post("/turn/patch_latest", {"narration_text": "Ren drops the silver compass down the chimney."})
    prompt = next_prompt(story, "Where is the silver compass?")
    assert "down the chimney" in prompt
    assert "back to Jordan Reed, who takes" not in prompt
    assert "Ren repeats the vault code, raven." in prompt, "the turn before is untouched"
    quote = rows(story, "SELECT content FROM events WHERE type = 'turn' AND turn_number = 5")
    assert "down the chimney" in quote[0][0]


FOUND = {
    "type": "attribute", "entity": REN, "attribute": "knowledge.vault_code",
    "new_value": "heron", "confidence": 0.95,
}


@pytest.mark.parametrize("leave", ["home", "power cut", "delete"])
def test_leaving_while_the_last_reply_is_still_being_read(app, monkeypatch, leave):
    plain = app.mock.reply

    def reply(system, prompt, schema):
        if schema and "changes" in (schema.get("properties") or {}):
            plain(system, prompt, schema)
            return "structured", json.dumps({"changes": [FOUND]})
        return plain(system, prompt, schema)

    monkeypatch.setattr(app.mock, "reply", reply)
    app.play_world()
    sid = app.post("/save")["session_id"]
    app.mock.structured_delay_s = 2
    app.mock.narrate = lambda _p: beat("Ren repeats the vault code, heron, and takes the coin." + ASH)
    app.turn("I tell Ren the vault code is heron.")
    assert app.get("/session/live")["pending_analyst"]
    if leave == "delete":
        assert app.http.delete(f"/sessions/{sid}").status_code == 200
        import time

        time.sleep(4)
        assert rows(app, "SELECT session_id FROM save_sessions WHERE session_id = ?", sid) == []
        return
    if leave == "home":
        app.post("/park")
    else:
        app.restart(hard=True)
    app.mock.structured_delay_s = 0
    app.post("/load", {"session_id": sid})
    assert state(app)["facts"] == [(REN, "vault_code", "heron")]


def test_a_branch_made_before_1_0_gets_its_past_back(story):
    """v0.9.0 branches owned no turns from before the fork, so they recalled nothing."""
    branch = story.post("/session/branch", {"turn": 4, "label": "Old"})["session_id"]
    story.stop()
    conn = sqlite3.connect(story.data / "saves" / "engine.db")
    ctx, meta = (json.loads(v) for v in conn.execute(
        "SELECT context_json, metadata_json FROM save_sessions WHERE session_id = ?", (branch,)
    ).fetchone())
    for doc in (ctx, meta):
        doc.pop("memory_self_contained")
    conn.execute("UPDATE save_sessions SET context_json = ?, metadata_json = ? WHERE session_id = ?",
                 (json.dumps(ctx), json.dumps(meta), branch))
    conn.execute("DELETE FROM events WHERE session_id = ?", (ctx["memory_event_id"],))
    conn.commit()
    conn.close()
    story.start()
    story.post("/load", {"session_id": branch})
    assert "under the willow" in next_prompt(story, "Where did I bury the obsidian tablet?")
