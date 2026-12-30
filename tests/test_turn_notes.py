"""Plain notes about old turns: found in other words, private, and never stale."""

import json

import pytest

from engine.memory import turn_notes
from engine.memory.events import edit_turn_quote, log_event
from engine.memory.identity import normalize_memory_event_id
from engine.memory.replay import purge_session_memory_after_turn
from engine.memory.retrieval_prompt import retrieve_memory_context
from engine.memory.schema import get_db_connection
from engine.memory.session_copy import copy_session_memory

SCENE = "Mira turned the lamp down. 'My brother drowned off Hollow Ford when I was nine,' she said."
NOTE = "Mira Ashford lost a sibling to the water as a child."
QUESTION = "Did somebody in your family die?"


@pytest.fixture
def story(monkeypatch):
    """Vectors by topic: the note and the question share one, the scene has its own."""

    def embed(text, _config=None, *, purpose="query"):
        axis = 0 if text in (NOTE, QUESTION) else 1 if "lamp" in text else 2
        vector = [1.0 if i == axis else 0.01 for i in range(768)]
        if "walked" in text:
            vector[0] = 0.5  # ordinary scenes sit closer to the question than the right one
        return vector, "test-model"

    monkeypatch.setattr("engine.memory.retrieval.embed_text_with_meta", embed)
    monkeypatch.setattr("engine.memory.retrieval.get_embedding", lambda text, _c=None: embed(text)[0])
    monkeypatch.setattr(turn_notes, "refresh_vectors", lambda *_a, **_k: None)
    sid = normalize_memory_event_id("turn-notes-story")
    log_event(sid, 1, "turn", SCENE, witnesses=["Jordan", "Mira"])
    for turn in range(2, 16):
        log_event(sid, turn, "turn", f"They walked on, day {turn}.", witnesses=["Jordan", "Mira", "Ren"])
    return sid


def _answer(content):
    return json.dumps({"notes": [NOTE] if "drowned" in content else []})


def _notes(sid):
    conn = get_db_connection()
    try:
        return [
            (row["turn_number"], row["content"])
            for row in conn.execute(
                "SELECT e.turn_number, n.content FROM event_notes n JOIN events e ON e.id = n.event_id "
                "WHERE e.session_id = ? ORDER BY e.turn_number",
                (sid,),
            )
        ]
    finally:
        conn.close()


def _found(sid, scene=("Jordan", "Mira")):
    rows = retrieve_memory_context(
        QUESTION, session_id=sid, include_graph=False, current_turn=16, scene_names=list(scene), meaning_extra=4,
    )
    return [row["turn_number"] for row in rows if "drowned" in row["content"]]


def test_a_question_in_other_words_finds_the_scene_itself(story):
    assert _found(story) == []
    assert turn_notes.write_missing_notes(story, 5, limit=9, ask=_answer) == 4
    rows = turn_notes.search_turn_notes(QUESTION, story, limit=3)
    assert (rows[0]["turn_number"], rows[0]["content"]) == (1, SCENE)
    assert _found(story) == [1]


def test_a_note_does_not_tell_a_scene_to_someone_who_missed_it(story):
    turn_notes.write_missing_notes(story, 5, limit=9, ask=_answer)
    assert _found(story, scene=("Jordan", "Ren")) == []


def test_the_newest_turn_waits_and_nothing_is_asked_twice(story):
    asked = []

    def ask(content):
        asked.append(content)
        return _answer(content)

    turn_notes.write_missing_notes(story, 5, limit=2, ask=ask)
    turn_notes.write_missing_notes(story, 5, limit=2, ask=ask)
    turn_notes.write_missing_notes(story, 5, limit=2, ask=ask)
    assert len(asked) == len(set(asked)) == 4
    assert not any("day 5" in content for content in asked)


def test_an_unusable_answer_is_tried_again_later(story):
    assert turn_notes.write_missing_notes(story, 5, ask=lambda _c: "[Router error]") == 0
    assert _notes(story) == []
    assert turn_notes.write_missing_notes(story, 5, limit=9, ask=_answer) == 4


def test_notes_go_with_the_turn_they_describe(story):
    turn_notes.write_missing_notes(story, 5, limit=9, ask=_answer)
    edit_turn_quote(story, 1, "Mira turned the lamp down and said nothing.")
    assert 1 not in dict(_notes(story))
    purge_session_memory_after_turn(story, 2)
    assert [turn for turn, _text in _notes(story)] == [2]


def test_a_turn_replaced_while_the_model_writes_gets_no_old_note(story):
    def ask(content):
        if "drowned" in content:
            edit_turn_quote(story, 1, "Mira said nothing by the lamp.")
        return _answer(content)

    turn_notes.write_missing_notes(story, 5, limit=9, ask=ask)
    assert NOTE not in dict(_notes(story)).values()


def test_a_branch_keeps_the_notes_up_to_the_fork(story):
    turn_notes.write_missing_notes(story, 5, limit=9, ask=_answer)
    branch = normalize_memory_event_id("turn-notes-branch")
    copy_session_memory(story, branch, 3)
    assert _notes(branch) == [row for row in _notes(story) if row[0] <= 3]


@pytest.mark.parametrize(
    "answer, notes",
    [
        ('```json\n{"notes": ["A  fact.", "", 3]}\n```', ["A fact."]),
        ('{"notes": []}', []),
        ("Sorry, no.", None),
        ("", None),
    ],
)
def test_only_a_real_answer_counts(answer, notes):
    assert turn_notes.parse_notes(answer) == notes
