"""What the narrator is handed from a long story: the last scene, the right old
turns, and the part of each turn that answers the question."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.context.prompts.blocks import history_window_turn_numbers
from engine.context.prompts.system import cast_for_prompt
from engine.memory.quote_scrub import excerpt_for_question, scrub_retrieved_quote
from engine.memory_store import ensure_memory_event_id, ensure_schema, log_event
from engine.message_format import format_episodic_turn_content
from engine.prompt_budget import hard_cap_prompt
from engine.witness_utils import event_is_scene_public


@pytest.fixture()
def sid(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return int(ensure_memory_event_id({"memory_session_id": "long-memory"}))


def _beats(n, size=300):
    return "\n".join(
        f"<player_action>line {i}</player_action>\n<narrator_response>beat {i} {'ash ' * (size // 4)}</narrator_response>"
        for i in range(1, n + 1)
    )


def test_a_full_prompt_gives_up_old_beats_not_the_last_scene():
    prompt = (
        "<canon>\nworld\n</canon>\n<history>\n" + _beats(20) + "\n</history>\n\n"
        "<memory_context>\nold\n</memory_context>\n<turn_frame>\nnow\n</turn_frame>\n"
    )
    capped, debug = hard_cap_prompt(prompt, 2500)
    assert debug["truncated"] and len(capped) <= 2500
    assert "beat 20 " in capped and "beat 19 " in capped
    assert "beat 1 " not in capped
    assert capped.count("<history>") == capped.count("</history>") == 1
    assert "<memory_context>" in capped
    first = capped.split("<history>\n", 1)[1]
    assert first.startswith("<player_action>"), "it opens on a line, not on an answer"


def test_memory_may_search_the_turns_history_had_no_room_for():
    history = [
        {"role": role, "content": "x"} for _ in range(8) for role in ("player", "narrator")
    ]
    ctx = {"turn_count": 10, "history": history}
    assert history_window_turn_numbers(ctx) == list(range(3, 11))
    ctx["_history_beats_sent"] = 2
    assert history_window_turn_numbers(ctx) == [9, 10]


def test_a_continued_beat_counts_as_shown():
    history = [{"role": "player", "content": "go"}] + [{"role": "narrator", "content": "x"}] * 3
    assert history_window_turn_numbers({"turn_count": 5, "history": history}) == [3, 4, 5]


@pytest.mark.parametrize(
    "witnesses, scene, shared",
    [
        (["Jordan", "Ren", "Kesh"], ["Jordan", "Ren"], True),  # a bystander left
        (["Jordan", "Mira"], ["Jordan"], True),  # alone with your own past
        (["Jordan", "Mira"], ["Jordan", "Ren"], False),  # Ren was not there
        (["Ren"], ["Jordan", "Ren"], False),
        (["Jordan", "Ren"], ["Jordan", "Ren", "Mira"], True),
        ([], ["Jordan"], False),
    ],
)
def test_who_a_past_scene_can_be_recalled_in_front_of(witnesses, scene, shared):
    assert event_is_scene_public(witnesses, scene) is shared


def _recall(sid, query, turn, **kw):
    from engine.memory.retrieval import retrieve_memory_context

    rows = retrieve_memory_context(
        query=query, session_id=sid, current_turn=turn, include_graph=False, allow_embed=False, **kw
    )
    return [int(r["turn_number"]) for r in rows]


def test_an_old_exact_answer_beats_recent_small_talk(sid):
    log_event(sid, 25, "turn", "Mira says the postern key hangs behind the chapel bell.")
    for n in range(26, 900):
        said = "lean close to Mira and lower my voice" if n % 7 == 0 else "walk on past the wet stones"
        log_event(sid, n, "turn", f"I {said}. The ash is bad today, step {n}.")
    question = "I lean close to Mira and lower my voice so nobody hears. Where is the postern key?"
    assert 25 in _recall(sid, question, 900)


def test_a_short_question_does_not_need_every_word(sid):
    log_event(sid, 3, "turn", "Mira points at the chalk marks on the lintel.")
    for n in range(4, 30):
        log_event(sid, n, "turn", f"The road goes on past milestone {n}.")
    assert _recall(sid, "Explain those marks", 30) == [3]


def test_turns_already_on_screen_do_not_use_up_the_slots(sid):
    log_event(sid, 5, "turn", "The postern key hangs behind the chapel bell.")
    for n in range(40, 50):
        log_event(sid, n, "turn", f"We talk about the postern key again, postern key, {n}.")
    assert 5 in _recall(sid, "Where is the postern key hanging now?", 50, exclude_turn_nos=range(40, 50))


def test_a_long_turn_is_quoted_where_it_answers():
    filler = " ".join(f"Ash falls on step {i}." for i in range(120))
    turn = f"{filler} Mira says the sluice password is heliotrope. {filler}"
    shown = excerpt_for_question(turn, "What is the sluice password?", 400)
    assert "heliotrope" in shown and len(shown) <= 400
    assert excerpt_for_question(turn, "", 400) == turn, "no question: the caller cuts the end as before"


def test_a_time_or_bond_the_player_asks_about_is_not_scrubbed():
    ctx = {"chrono": {"enabled": False}}
    quote = "The barge leaves the tannery steps on Thursday. See you Monday."
    shown = scrub_retrieved_quote(quote, ctx, "When does the barge leave the tannery steps?")
    assert "Thursday" in shown and "Monday" not in shown
    assert scrub_retrieved_quote(quote, ctx) == ""


def test_a_quote_never_carries_that_turns_ledger():
    raw = 'Ren nods.\n<ledger>\nfact Ren Carver vault_code "heron"\n</ledger>'
    assert format_episodic_turn_content("Jordan", "Well?", raw) == "Jordan: Well?\nNarrator: Ren nods."
    assert scrub_retrieved_quote(raw, {}) == "Ren nods."  # saves from 0.9 have it on file


def test_only_the_prompt_limits_the_cast():
    cast = [{"name": n} for n in ("Ren Carver", "Mira", "Kesh", "Haddow", "Tobin", "Jordan Reed", "Sister Ode")]
    ctx = {"characters": cast, "user_character": "Jordan Reed"}
    shown = [c["name"] for c in cast_for_prompt(ctx, "I turn to Sister Ode.", 5)]
    assert shown[:2] == ["Jordan Reed", "Sister Ode"] and len(shown) == 5
    assert ctx["characters"] is cast and len(cast) == 7


def test_turns_without_a_vector_get_one_on_load(sid, monkeypatch):
    from engine.context import session_lifecycle as life

    for n in (1, 2, 3):
        log_event(sid, n, "turn", f"beat {n}")
    other = int(ensure_memory_event_id({"memory_session_id": "another-save"}))
    log_event(other, 1, "turn", "not this one")
    done = []
    monkeypatch.setattr(
        "engine.memory.retrieval._embed_and_store_event", lambda _id, text, _cfg: done.append(text)
    )
    threads = []
    from engine.memory import schema

    spawn = schema.spawn_db_thread
    monkeypatch.setattr(schema, "spawn_db_thread", lambda *a, **k: threads.append(spawn(*a, **k)))
    ctx = {"memory_session_id": "long-memory", "state_manager": SimpleNamespace(config={})}
    life.embed_missing_turns(ctx)
    assert not threads, "no embedder, nothing to do"
    life.embed_missing_turns({**ctx, "memory_embeddings_enabled": True})
    threads[0].join(10)
    assert sorted(done) == ["beat 1", "beat 2", "beat 3"]
