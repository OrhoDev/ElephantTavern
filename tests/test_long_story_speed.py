"""A long story stays quick: small saves, few database openings, indexed removals."""

from __future__ import annotations

import sqlite3

import pytest

import engine.memory.schema as schema
from api.turn_log_hygiene import FULL_DIAGNOSTICS_TURNS, prune_live_turn_log_runtime, sanitize_turn_log_for_persistence
from engine.memory.mentions import rebuild_session_mentions
from engine.memory_store import normalize_memory_event_id, replace_turn_episodic_event


def _turn(n: int) -> dict:
    def diagnostics() -> dict:
        return {"narrator_system": "x" * 5000, "nce": {"a": 1}, "analyst_pipeline": {"n": n}, "skill_roll": {"n": n}}

    return {
        "turn": n, "narration_text": f"scene {n}", "diagnostics": diagnostics(),
        "drafts": [{"narration_text": f"scene {n}", "diagnostics": diagnostics()}],
        "_runtime": {"turn": n, "pre_context": {"scene": "Gate", "_narrator_prompt_parts": {"stable": "y" * 9000}}},
    }


def test_old_turns_keep_their_story_and_lose_the_debug_output():
    log = [_turn(n) for n in range(1, 31)]
    prune_live_turn_log_runtime(log)
    saved = sanitize_turn_log_for_persistence(log)
    for row in saved[:-FULL_DIAGNOSTICS_TURNS]:
        for part in (row, row["drafts"][0]):
            assert part["narration_text"] == f"scene {row['turn']}"
            assert part["diagnostics"] == {"analyst_pipeline": {"n": row["turn"]}, "skill_roll": {"n": row["turn"]}}
    for row in saved[-FULL_DIAGNOSTICS_TURNS:]:
        assert row["diagnostics"]["nce"] == row["drafts"][0]["diagnostics"]["nce"] == {"a": 1}
    assert saved[-1]["_runtime"]["pre_context"]["scene"] == "Gate"
    assert "_narrator_prompt_parts" not in saved[-1]["_runtime"]["pre_context"]


def test_saving_again_keeps_the_day_a_story_began_without_reading_it_whole(monkeypatch):
    import engine.context.session_persist as persist
    from engine.session_store import load_session_metadata, persist_session

    persist_session({"metadata": {"session_id": "speed-date", "world": "w", "created_at": "2020-01-01"},
                     "context": {}, "turn_log": []})
    monkeypatch.setattr(persist, "db_load_session", lambda *_a: pytest.fail("read the whole story"))
    persist.save_session({"world": "w", "history": [], "characters": []}, session_id="speed-date", turn_log=[_turn(1)])
    assert load_session_metadata("speed-date")["created_at"] == "2020-01-01"
    assert load_session_metadata("speed-nothing") is None


def test_views_open_the_database_once(monkeypatch):
    schema.ensure_schema()
    opened = []
    real = schema._open
    monkeypatch.setattr(schema, "_open", lambda: opened.append(1) or real())
    with schema.one_read_connection():
        for _ in range(5):
            conn = schema._connect()
            conn.execute("SELECT 1").fetchone()
            conn.close()
        with schema.one_read_connection():
            schema.get_db_connection().execute("SELECT 1")
    assert len(opened) == 1
    after = schema._connect()
    after.close()
    with pytest.raises(sqlite3.ProgrammingError):
        after.execute("SELECT 1")


def test_a_shared_connection_forgets_unfinished_writes_and_other_databases(tmp_path):
    schema.ensure_schema()
    with schema.one_read_connection():
        conn = schema._connect()
        conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('half', 'item', 'speed')")
        conn.close()
        assert schema._connect().execute("SELECT count(*) FROM entities WHERE world_id = 'speed'").fetchone()[0] == 0
        with schema.use_db_path(tmp_path / "other.db"):
            other = schema._connect()
            assert other.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0
            other.close()


def test_removing_facts_uses_an_index():
    schema.ensure_schema()
    conn = schema.get_db_connection()
    try:
        for table in ("attributes", "relations"):
            plan = conn.execute(f"EXPLAIN QUERY PLAN SELECT 1 FROM {table} WHERE superseded_by = ?", (1,)).fetchall()
            assert f"idx_{table}_superseded_by" in str([tuple(row) for row in plan])
    finally:
        conn.close()


def test_a_rebuild_reads_the_known_names_once(monkeypatch):
    import engine.memory.mentions as mentions

    sid = normalize_memory_event_id("speed-names")
    for n in range(1, 6):
        replace_turn_episodic_event(sid, n, f"Turn {n}: the brass compass.", witnesses=["Ren"])
    asked = []
    monkeypatch.setattr(mentions, "collect_known_phrases", lambda *_a, **_k: asked.append(1) or ["brass compass"])
    assert rebuild_session_mentions(sid) == 5 and len(asked) == 1
