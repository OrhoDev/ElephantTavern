"""Is this right? One reply against what the chat remembers."""

from __future__ import annotations

import json
import re

import pytest

from engine.memory.check_reply import check_reply
from engine.memory.events import log_event
from engine.memory.identity import normalize_memory_event_id
from engine.memory.note_fixes import forget_scene
from engine.memory.schema import get_db_connection
from tests.test_lasting_facts import _note

REPLY = 'Dana: "Who raised you?"\nNarrator: Ren shrugs. <Ren Carver>My sister did, in Orrin.</Ren Carver>'


@pytest.fixture
def story():
    sid = normalize_memory_event_id("check-reply-story")
    for turn, seen, note in (
        (2, ["Dana", "Ren Carver"], "Ren Carver is an only child."),
        (3, ["Mira Ashford"], "Mira Ashford hid the ledger."),
        (4, ["Dana", "Ren Carver"], "Ren Carver was born in Vell."),
        (9, ["Dana", "Ren Carver"], "Ren Carver has a sister."),
    ):
        log_event(sid, turn, "turn", f"Narrator: day {turn}.", witnesses=seen)
        _note(sid, turn, note)
    log_event(sid, 7, "turn", REPLY, witnesses=["Dana", "Ren Carver"])
    conn = get_db_connection()
    with conn:
        conn.execute("UPDATE event_notes SET about = 'Ren Carver' WHERE content != ''")
    conn.close()
    return sid


def _check(sid, *clashes, turn=7):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return json.dumps({"clashes": [dict(zip(("n", "said"), row)) for row in clashes]})

    return check_reply(sid, turn, player="Dana", ask=ask), (asked or [""])[0]


def test_it_names_the_fact_and_the_words(story):
    result, prompt = _check(story, (1, "My sister did, in Orrin."))
    assert result["checked"] == 2
    assert [(c["turn_number"], c["text"], c["said"]) for c in result["clashes"]] == [
        (2, "Ren Carver is an only child.", "My sister did, in Orrin."),
    ]
    assert re.findall(r"^\d+\. \(turn (\d+)\)", prompt, re.M) == ["2", "4"], "only older scenes the player was in"
    assert "Who raised you" not in prompt, "the player's own line is not the reply"


def test_made_up_quotes_and_numbers_are_dropped(story):
    result, _prompt = _check(story, (1, "My brother did."), (9, "My sister did"), (2, "in Orrin"), (2, "in Orrin"), (1, ""))
    assert [c["turn_number"] for c in result["clashes"]] == [4]


def test_nothing_remembered_costs_no_request(story):
    result, prompt = _check(story, turn=2)
    assert (result, prompt) == ({"checked": 0, "clashes": []}, "")


def test_a_forgotten_scene_is_not_held_against_a_reply(story):
    conn = get_db_connection()
    event = conn.execute("SELECT id FROM events WHERE session_id = ? AND turn_number = 2", (story,)).fetchone()[0]
    conn.close()
    forget_scene(story, event)
    assert _check(story)[0]["checked"] == 1


@pytest.mark.parametrize("answer", ["", "sorry", "[]", '{"clashes": 3}'])
def test_no_answer_is_not_the_same_as_nothing_wrong(story, answer):
    assert check_reply(story, 7, player="Dana", ask=lambda _p: answer) is None


def test_a_reply_that_is_gone(story):
    with pytest.raises(LookupError):
        check_reply(story, 40, player="Dana", ask=lambda _p: '{"clashes": []}')
