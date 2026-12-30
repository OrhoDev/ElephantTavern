"""Lasting facts from old turns are listed in the prompt, whatever words the player uses."""

import json
import re

import pytest

from engine.memory import lasting_facts as lf
from engine.memory.events import log_event
from engine.memory.identity import normalize_memory_event_id
from engine.memory.replay import purge_session_memory_after_turn
from engine.memory.schema import get_db_connection
from engine.memory.session_copy import copy_session_memory
from tests.helpers.prompt_ctx import ashfallish_ctx

FACT = "Jordan Reed's real name is Jordan Marrow."


@pytest.fixture
def ctx(monkeypatch):
    c = ashfallish_ctx()
    names = ("Jordan Reed", "Ren Carver", "Mira Ashford")
    monkeypatch.setattr(c["state_manager"], "characters", {n: {"name": n, "state": {}} for n in names})
    c["characters"] = [{"name": n, "character_id": n.lower().replace(" ", "_"), "state": {}} for n in names[:2]]
    return c


def _note(sid, turn, *notes):
    conn = get_db_connection()
    with conn:
        event = conn.execute(
            "SELECT id FROM events WHERE session_id = ? AND turn_number = ? AND type = 'turn'", (sid, turn)
        ).fetchone()[0]
        conn.executemany(
            "INSERT INTO event_notes (event_id, content, embedding, model) VALUES (?, ?, X'', '')",
            [(event, note) for note in notes],
        )
    conn.close()


def _pick_names(lines):
    """A model that calls every note about a real name lasting."""
    return json.dumps({"lasting": [
        {"n": int(line.split(" | ")[0]), "who": "Jordan Reed"} for line in lines.splitlines() if "real name" in line
    ]})


@pytest.fixture
def story():
    sid = normalize_memory_event_id("lasting-facts-story")
    for turn in range(1, 31):
        log_event(sid, turn, "turn", f"They walked on, day {turn}.", witnesses=["Jordan Reed", "Mira Ashford"])
        _note(sid, turn, FACT if turn == 4 else f"Mira counted the carts on day {turn}.")
    return sid


def _facts(sid, **kw):
    return [(row["turn_number"], row["fact"]) for row in lf.lasting_facts(sid, **kw)]


def test_notes_are_sorted_in_batches_and_only_once(story):
    asked = []

    def ask(lines):
        asked.append(lines)
        return _pick_names(lines)

    assert lf.sort_new_notes(story, 10, ask=ask) == 0, "nine notes are not worth a request"
    assert lf.sort_new_notes(story, 30, ask=ask) == 29, "the newest turn may still be regenerated"
    assert lf.sort_new_notes(story, 30, ask=ask) == 0
    assert len(asked) == 1
    assert _facts(story) == [(4, FACT)]


def test_an_unusable_answer_is_tried_again_later(story):
    asked = []
    useless = lambda lines: asked.append(lines) or ""  # noqa: E731
    assert lf.sort_new_notes(story, 30, ask=useless) == 0
    assert lf.sort_new_notes(story, 31, ask=useless) == 0
    assert len(asked) == 1, "a model that cannot do it is not paid on every turn"
    assert lf.sort_new_notes(story, 40, ask=_pick_names) == 30


def test_rewind_and_branch_take_the_fact_along(story):
    lf.sort_new_notes(story, 30, ask=_pick_names)
    branch = normalize_memory_event_id("lasting-facts-branch")
    copy_session_memory(story, branch, 10)
    assert _facts(branch) == [(4, FACT)]
    purge_session_memory_after_turn(story, 3)
    assert _facts(story) == []
    assert _facts(branch) == [(4, FACT)]


@pytest.mark.parametrize("answer, picked", [
    ('{"lasting": [{"n": 2, "who": " Mira  Ashford "}, {"n": 9, "who": "X"}, {"n": 1}, "no"]}', {2: "Mira Ashford"}),
    ('{"lasting": []}', {}),
    ('{"lasting": null}', None),
    ("[]", None),
    ("", None),
])
def test_only_a_real_answer_counts(answer, picked):
    assert lf.parse_lasting(answer, 3) == picked


def test_a_database_from_1_0_gets_the_column_and_keeps_its_notes(story, monkeypatch):
    import engine.memory_store as store
    from engine.memory.schema import ensure_schema

    conn = get_db_connection()
    conn.executescript(
        """
        CREATE TABLE notes_1_0 (
            id INTEGER PRIMARY KEY,
            event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            content TEXT NOT NULL, embedding BLOB NOT NULL, model TEXT NOT NULL
        );
        INSERT INTO notes_1_0 SELECT id, event_id, content, embedding, model FROM event_notes;
        DROP TABLE event_notes;
        ALTER TABLE notes_1_0 RENAME TO event_notes;
        """
    )
    conn.close()
    monkeypatch.setattr(store, "_schema_ready", False)
    ensure_schema()
    assert lf.sort_new_notes(story, 30, ask=_pick_names) == 29
    assert _facts(story) == [(4, FACT)]


@pytest.fixture
def told(ctx):
    """Jordan told Ren one thing and Mira another, long ago."""
    from engine.memory_store import ensure_memory_event_id, replace_turn_episodic_event, resolve_memory_event_id

    ctx["memory_session_id"] = "lasting-facts-prompt"
    ensure_memory_event_id(ctx)
    sid = resolve_memory_event_id(ctx)
    for turn, who, note in (
        (3, "Ren Carver", "Jordan Reed is allergic to walnuts."),
        (4, "Mira Ashford", "Jordan Reed is afraid of deep water."),
    ):
        replace_turn_episodic_event(
            sid, turn, f"Narrator: They talk by the carts, day {turn}.", witnesses=["Jordan Reed", who], context=ctx
        )
        _note(sid, turn, note)
    conn = get_db_connection()
    with conn:
        conn.execute("UPDATE event_notes SET about = 'Jordan Reed' WHERE content LIKE 'Jordan Reed is%'")
    conn.close()
    ctx["turn_count"] = 60
    return ctx


def _listed(ctx, line):
    from engine.context import build_prompt

    found = re.search(r"\[LASTING\].*?(?=\n\[|\n</memory_context>)", build_prompt(ctx, line), re.S)
    return found.group(0) if found else ""


def test_the_prompt_lists_what_the_person_here_was_told_and_nothing_else(told):
    listed = _listed(told, "Ren, you're cooking tonight.")
    assert "- Turn 3: Jordan Reed is allergic to walnuts." in listed
    assert "deep water" not in listed, "only Mira heard that"


def test_someone_who_missed_it_is_named_next_to_the_fact(told):
    told["characters"].append({"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}})
    listed = _listed(told, "Shall we eat?")
    assert "- Turn 3 (Mira Ashford not present and has not heard this): Jordan Reed is allergic" in listed
    assert "- Turn 4 (Ren Carver not present and has not heard this): Jordan Reed is afraid" in listed


def test_the_list_stays_short_and_does_not_take_room_from_old_scenes(told):
    from engine.context.prompts.assemble_memory import _LASTING_CHARS
    from engine.memory_store import resolve_memory_event_id

    before = _listed(told, "Shall we eat?")
    _note(resolve_memory_event_id(told), 3, *(f"Jordan Reed is owed {n} silver by a cousin." for n in range(200)))
    conn = get_db_connection()
    with conn:
        conn.execute("UPDATE event_notes SET about = 'Jordan Reed' WHERE content LIKE 'Jordan Reed is%'")
    conn.close()
    listed = _listed(told, "Shall we eat?")
    assert len(before) < len(listed) < _LASTING_CHARS + 200


def _vectors(monkeypatch):
    """Every note and every message gets the same vector, so all notes are close."""
    from engine.memory.vec_index import pack_f32

    conn = get_db_connection()
    with conn:
        conn.execute("UPDATE event_notes SET embedding = ?, model = 'm'", (pack_f32([1.0, 0.0]),))
    conn.close()
    monkeypatch.setattr("engine.memory.retrieval.embed_text_with_meta", lambda *_a, **_k: ([1.0, 0.0], "m"))


def _picker(monkeypatch, choose):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        lines = [line for line in prompt.splitlines() if re.match(r"\d+\. ", line)]
        return json.dumps({"pick": [int(x.split(".")[0]) for x in lines if choose in x]})

    monkeypatch.setattr(lf, "_ask_pick", ask)
    monkeypatch.setattr(lf, "_last_pick", ("", None))
    return asked


def test_the_model_picks_what_the_message_calls_for(told, monkeypatch):
    from engine.memory_store import resolve_memory_event_id

    _note(resolve_memory_event_id(told), 3, "Ren sold a lamp to a tall scribe.", "Ren hid the ladder.")
    _vectors(monkeypatch)
    asked = _picker(monkeypatch, "tall scribe")
    listed = _listed(told, "Who bought the lamp?")
    assert "- Turn 3: Ren sold a lamp to a tall scribe." in listed
    assert "walnuts" not in listed and "ladder" not in listed
    assert "answers from it" in listed
    assert "Who bought the lamp?" in asked[0] and "walnuts" in asked[0]
    assert "deep water" not in asked[0], "only Mira heard that"
    _listed(told, "Who bought the lamp?")
    assert len(asked) == 1, "the same prompt is not paid for twice"


def test_the_best_picks_stand_right_after_the_message(told, monkeypatch):
    from engine.context import build_prompt

    _picker(monkeypatch, "walnuts")
    after = build_prompt(told, "Hungry?").split("</user_action>")[1]
    assert "walnuts" in after.split("<needed>")[1].split("</needed>")[0]
    _picker(monkeypatch, "nothing fits")
    assert "<needed>" not in build_prompt(told, "Hungry?")
    monkeypatch.setattr(lf, "_ask_pick", lambda _p: "")
    assert "<needed>" not in build_prompt(told, "Hungry again?"), "nobody chose, so nothing is pushed"


def test_the_choice_knows_the_last_reply_and_what_was_called_off(told, monkeypatch):
    asked = _picker(monkeypatch, "walnuts")
    told["history"] = [{"role": "narrator", "content": "Ren stirs the pot. He asks what you cannot eat.\n<ledger>\nfact \"pot\" state \"warm\"\n</ledger>"}]
    told["session_commitments"] = [
        {"id": "a", "who": "Ren Carver", "with": "Jordan Reed", "what": "meet in pump room six", "status": "dropped"},
        {"id": "b", "who": "Ren Carver", "with": "Jordan Reed", "what": "meet at the seed vault", "status": "open"},
    ]
    _listed(told, "You know that already.")
    before = asked[0].split("<message>")[0]
    assert "He asks what you cannot eat." in before and "<ledger>" not in before
    off = before.split("<called_off>")[1].split("</called_off>")[0]
    assert "pump room six" in off and "seed vault" not in off


def test_close_notes_keep_their_room_in_a_long_story():
    """At turn 250 the lasting facts alone filled the list, and the newest plan was never read."""
    many = [{"note_id": n, "turn_number": n, "fact": f"Lasting fact {n} " + "x" * 90, "about": "Jordan"} for n in range(1, 400)]
    plan = {"note_id": 999, "turn_number": 390, "fact": "They meet at the seed vault now.", "about": ""}
    asked = []
    lf.pick_needed("Where do we meet?", [*many, plan], ask=lambda p: asked.append(p) or '{"pick": []}')
    assert "seed vault" in asked[0]


def test_the_question_is_also_searched_without_the_stage_directions():
    assert lf._ways_to_ask('I turn to Ilse. "Where do we meet?"') == ["Where do we meet?", 'I turn to Ilse. "Where do we meet?"']
    assert lf._ways_to_ask("I open the blue door.") == ["I open the blue door."]
    assert lf._ways_to_ask("  ") == []


def test_nothing_is_listed_when_nothing_is_needed(told, monkeypatch):
    _picker(monkeypatch, "no such fact")
    assert _listed(told, "I wait.") == ""


@pytest.mark.parametrize("answer", ["", "Sorry.", '{"pick": null}', None])
def test_without_an_answer_the_closest_lasting_facts_are_listed(told, monkeypatch, answer):
    from engine.memory_store import resolve_memory_event_id

    _note(resolve_memory_event_id(told), 3, "Ren hid the ladder.")
    _vectors(monkeypatch)

    def ask(_prompt):
        if answer is None:
            raise RuntimeError("no connection")
        return answer

    monkeypatch.setattr(lf, "_ask_pick", ask)
    listed = _listed(told, "Ren, you're cooking tonight.")
    assert "walnuts" in listed and "ladder" not in listed
    assert "answers from it" not in listed, "nobody checked that they fit this message"


def test_a_slow_model_does_not_hold_up_the_reply(monkeypatch):
    import threading

    monkeypatch.setattr(lf, "_PICK_SECONDS", 0.05)
    never = threading.Event()
    assert lf.pick_needed("Hello?", [{"note_id": 1, "turn_number": 1, "fact": "x"}], ask=lambda _p: never.wait(5)) is None
    never.set()


@pytest.mark.parametrize("provider, asked", [("ollama", 0), ("local_openai", 0), ("openrouter", 1)])
def test_only_a_model_online_is_asked(monkeypatch, provider, asked):
    import engine.llm_router as router
    from engine.model_config import FallbackChain, ModelAssignment

    calls = []
    chain = FallbackChain([ModelAssignment(provider=provider, model="some-model", max_tokens=0, temperature=0.1)])
    monkeypatch.setattr(router, "get_routing_config", lambda: {"analyst": chain})
    monkeypatch.setattr(router, "ask_sync", lambda *a, **_k: calls.append(a) or ('{"pick": [1]}', 1, 1, ""))
    assert lf._ask_pick("facts") == ('{"pick": [1]}' if asked else "")
    assert len(calls) == asked


def test_picks_are_real_numbers_once_each():
    assert lf.parse_picks('{"pick": [3, 1, 3, 9, 0]}', 4) == [3, 1]
