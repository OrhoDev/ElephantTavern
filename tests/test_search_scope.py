"""A search looks through everything that belongs to it, and through nothing else."""

from __future__ import annotations

import random
import sqlite3

import pytest

import engine.memory.retrieval as retrieval
import engine.memory.retrieval_semantic as semantic
from engine.memory import vec_index
from engine.memory.schema import get_db_connection
from engine.memory_store import normalize_memory_event_id, replace_turn_episodic_event
from engine.nce.activation import activate
from engine.nce.models import LoreEntry

WIDTH = 8
needs_vec = pytest.mark.skipif(not retrieval._SQLITE_VEC_AVAILABLE, reason="sqlite-vec is optional")


def _vector(text: str) -> list[float]:
    rng = random.Random(text)
    return [rng.gauss(0, 1) for _ in range(WIDTH)]


@pytest.fixture
def embedder(monkeypatch):
    monkeypatch.setattr(retrieval, "embed_text_with_meta", lambda text, *_a, **_k: (_vector(text), "toy:one"))
    monkeypatch.setattr(retrieval, "get_embedding", lambda text, *_a, **_k: _vector(text))
    assert vec_index.rebuild_index("toy:one", WIDTH)


def _story(name: str, turns: int) -> tuple[int, list[int]]:
    sid = normalize_memory_event_id(name)
    ids = [replace_turn_episodic_event(sid, n, f"scene {n}", witnesses=["Ren"]) for n in range(1, turns + 1)]
    for n, event in enumerate(ids, start=1):
        retrieval._embed_and_store_event(event, f"scene {n}")
    return sid, ids


def _indexed(ids: list[int]) -> int:
    conn = get_db_connection()
    try:
        return conn.execute(f"SELECT count(*) FROM event_vec WHERE rowid IN ({','.join(map(str, ids))})").fetchone()[0]
    finally:
        conn.close()


@needs_vec
@pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 38), reason="older SQLite filters afterwards")
def test_other_chats_do_not_crowd_out_this_one(embedder, monkeypatch):
    monkeypatch.setattr(semantic, "semantic_ann_k", lambda limit: limit)
    mine, _ = _story("scope-mine", 12)
    for copy in range(6):
        _story(f"scope-branch-{copy}", 12)
    hits = retrieval.search_events_semantic("scene 5", mine, limit=8)
    assert len(hits) == 8 and {h["session_id"] for h in hits} == {mine} and hits[0]["turn_number"] == 5
    seen = retrieval.search_events_semantic_witnessed("scene 5", mine, "Ren", limit=4, current_turn=6)
    assert len(seen) == 4 and all(h["turn_number"] <= 6 for h in seen)
    assert retrieval.search_events_semantic_witnessed("scene 5", mine, "Ash", limit=4) == []


@needs_vec
@pytest.mark.parametrize("kept_model", ["toy:one", "toy:before"])
def test_an_index_rebuild_cut_short_is_finished_later(embedder, kept_model):
    sid, ids = _story(f"scope-cut-{kept_model}", 10)
    conn = get_db_connection()
    conn.execute(f"DELETE FROM event_vec WHERE rowid IN ({','.join(map(str, ids[4:]))})")
    conn.executemany("UPDATE event_embeddings SET model = ? WHERE event_id = ?", [(kept_model, i) for i in ids[4:]])
    conn.commit()
    conn.close()
    assert _indexed(ids) == 4
    semantic.backfill_embeddings(session_id=sid)
    assert _indexed(ids) == 10
    assert retrieval.search_events_semantic("scene 9", sid, limit=1)[0]["turn_number"] == 9


@pytest.mark.parametrize(
    "key,text,hit",
    [("Bo", "a word about the border", False), ("Bo", "where is bo?", True), ("Ash", "he washed", False),
     ("Orc", "two orcs wait", True), ("Fire", "the campfire", True), ("綾", "綾は笑う", True), ("брод", "иду к броду", True)],
)
def test_a_short_key_is_a_word_of_its_own(key, text, hit):
    entry = LoreEntry(id="e", title=key, keys=[key], content="x")
    assert bool(activate([entry], text)[1]) is hit


def test_the_search_box_finds_short_names_and_unspaced_scripts():
    from engine.session_store import persist_session, search_session_turns, search_turns

    log = [{"turn": 1, "user_input": "I greet Bo.", "narration_text": "Bo nods."},
           {"turn": 2, "user_input": "橋へ行く", "narration_text": "税吏が橋を見張っている。"}]
    persist_session({"metadata": {"session_id": "scope-box", "world": "w"}, "context": {"history": []}, "turn_log": log})
    assert [r["turn_no"] for r in search_session_turns("scope-box", "Bo")] == [1]
    assert [r["turn_no"] for r in search_session_turns("scope-box", "税吏は誰？")] == [2]
    assert [(r["session_id"], r["turn_no"]) for r in search_turns("税吏")] == [("scope-box", 2)]
