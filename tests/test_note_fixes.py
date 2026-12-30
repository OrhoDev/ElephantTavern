"""The player corrects or forgets what the narrator remembers, for this chat only."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from engine.context import build_prompt
from engine.memory import note_fixes as nf
from engine.memory.identity import normalize_memory_event_id
from engine.memory.replay import purge_session_memory_after_turn
from engine.memory.schema import get_db_connection
from engine.memory.session_copy import copy_session_memory
from engine.memory.transfer import apply_session_memory_graph, dump_session_memory_graph
from engine.memory.turn_notes import _turns_without_notes, refresh_vectors, search_turn_notes
from engine.memory_store import resolve_memory_event_id
from tests.test_lasting_facts import _facts, _listed, ctx, told  # noqa: F401

RIGHT = "Jordan Reed is allergic to almonds, not walnuts."


@pytest.fixture
def sid(told):  # noqa: F811
    return resolve_memory_event_id(told)


def _ids(session_id, turn=3):
    conn = get_db_connection()
    try:
        return tuple(conn.execute(
            "SELECT n.id, e.id FROM event_notes n JOIN events e ON e.id = n.event_id "
            "WHERE e.session_id = ? AND e.turn_number = ? AND n.content != ''", (session_id, turn)
        ).fetchone())
    finally:
        conn.close()


def test_a_corrected_fact_is_what_the_narrator_reads(told, sid):  # noqa: F811
    note, _event = _ids(sid)
    assert nf.fix_note(sid, note, f"  {RIGHT}\n")
    listed = _listed(told, "Ren, you're cooking tonight.")
    assert f"- Turn 3: {RIGHT} (Corrected by the player: this is the true version.)" in listed
    assert "allergic to walnuts." not in listed
    assert nf.memory_state(sid, [note], []) == {"notes": {str(note): {"text": RIGHT, "edited": True}}, "scenes": {}}


def test_a_quoted_scene_says_what_was_corrected_about_it(told, sid):  # noqa: F811
    note, _event = _ids(sid)
    nf.fix_note(sid, note, RIGHT)
    prompt = build_prompt(told, "What did we say when we talked by the carts on day 3?")
    quote = re.search(r"\[EPISODIC\].*?</memory_context>", prompt, re.S).group(0)
    assert f"(Corrected by the player, and this wins over the quote: {RIGHT})" in quote


def test_a_forgotten_fact_is_gone_and_not_written_again(told, sid):  # noqa: F811
    note, _event = _ids(sid)
    assert nf.fix_note(sid, note, "")
    assert "allergic" not in build_prompt(told, "Ren, you're cooking tonight.")
    assert 3 not in [row["turn_number"] for row in _turns_without_notes(sid, 60, 50)]


def test_a_forgotten_scene_never_comes_back_until_it_is_allowed(told, sid):  # noqa: F811
    _note, event = _ids(sid)
    ask = "What did we say when we talked by the carts on day 3?"
    assert "carts, day 3" in build_prompt(told, ask)
    assert nf.forget_scene(sid, event) and nf.forget_scene(sid, event)
    prompt = build_prompt(told, ask)
    assert "carts, day 3" not in prompt and "allergic" not in prompt
    assert nf.memory_state(sid, [], [event])["scenes"] == {str(event): {"forgotten": True}}
    assert nf.forget_scene(sid, event, False)
    assert "carts, day 3" in build_prompt(told, ask)


def test_a_branch_keeps_the_fix_and_later_fixes_stay_apart(told, sid):  # noqa: F811
    note, event = _ids(sid)
    nf.fix_note(sid, note, RIGHT)
    nf.forget_scene(sid, event)
    branch = normalize_memory_event_id("note-fixes-branch")
    copy_session_memory(sid, branch, 10)
    assert nf.forgotten_turns(branch) == {3}
    copied, copied_event = _ids(branch)
    assert nf.corrections([copied_event]) == {copied_event: [RIGHT]}
    assert not nf.fix_note(branch, note, "Changed from the other chat."), "that note belongs to the first chat"
    assert not nf.forget_scene(branch, event)
    assert nf.memory_state(branch, [note], [event]) == {"notes": {}, "scenes": {}}
    nf.fix_note(branch, copied, "Only here.")
    assert (3, RIGHT) in _facts(sid) and (3, "Only here.") in _facts(branch)


def test_an_export_brings_the_notes_and_the_fixes(told, sid, monkeypatch):  # noqa: F811
    note, event = _ids(sid)
    nf.fix_note(sid, note, RIGHT)
    nf.forget_scene(sid, event)
    graph = json.loads(json.dumps(dump_session_memory_graph(told)))
    copy = {"memory_session_id": "note-fixes-import", "world": told.get("world")}
    apply_session_memory_graph(copy, graph)
    new = resolve_memory_event_id(copy)
    copied, copied_event = _ids(new)
    assert new != sid and nf.forgotten_turns(new) == {3}
    assert nf.corrections([copied_event]) == {copied_event: [RIGHT]}
    assert _facts(new) == _facts(sid)
    assert len(_turns_without_notes(new, 60, 50)) == len(_turns_without_notes(sid, 60, 50)), "read again by the model"

    monkeypatch.setattr("engine.memory.retrieval.embed_text_with_meta", lambda *_a, **_k: ([1.0, 0.0], "m"))
    monkeypatch.setattr("engine.embedding.resolve_embedding_settings", lambda _c=None: SimpleNamespace(model_key="m"))
    assert search_turn_notes("Who cannot eat nuts?", new, limit=99) == []
    refresh_vectors(new, None, limit=-1)
    assert RIGHT in [row["note"] for row in search_turn_notes("Who cannot eat nuts?", new, limit=99)]


def test_an_export_from_before_notes_still_loads(told, sid):  # noqa: F811
    graph = dump_session_memory_graph(told)
    for name in ("notes", "goals", "set_aside"):
        graph.pop(name)
    copy = {"memory_session_id": "note-fixes-old", "world": told.get("world")}
    assert apply_session_memory_graph(copy, graph) == len(graph["events"])
    broken = {**graph, "notes": [None, {}, {"event": "x"}, {"event": 10**9, "text": "No such turn."}], "goals": "?",
              "set_aside": [{"turn": 1}, {"turn": 1, "ordinal": 0, "payload": "text"}]}
    copy = {"memory_session_id": "note-fixes-broken", "world": told.get("world")}
    assert apply_session_memory_graph(copy, broken) == len(graph["events"])
    assert not _facts(resolve_memory_event_id(copy))


def test_a_rewind_takes_the_fix_with_the_turn(told, sid):  # noqa: F811
    _note, event = _ids(sid)
    nf.forget_scene(sid, event)
    purge_session_memory_after_turn(sid, 2)
    assert nf.forgotten_turns(sid) == set()
