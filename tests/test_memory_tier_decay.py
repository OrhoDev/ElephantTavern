"""Temporal decay for episodic vs core memory tiers."""

import sqlite3
from datetime import datetime

import pytest

from engine.memory.retrieval import search_events_bm25
from engine.memory_store import ensure_schema, normalize_memory_event_id


@pytest.fixture()
def mem_db(tmp_path, monkeypatch):
    db_path = tmp_path / "mem.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return db_path


def _insert_event(conn, sid: int, turn: int, content: str, tier: str, ts: int):
    conn.execute(
        """INSERT INTO events (session_id, turn_number, type, content, memory_tier, created_at)
           VALUES (?, ?, 'action', ?, ?, ?)""",
        (sid, turn, content, tier, ts),
    )
    row = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO events_fts (rowid, content) VALUES (?, ?)",
        (row, content),
    )


def test_episodic_decay_ranks_recent_higher(mem_db):
    sid = normalize_memory_event_id("decay-test")
    conn = sqlite3.connect(str(mem_db))
    ts = int(datetime.now().timestamp())
    _insert_event(conn, sid, 1, "ancient banquet feast celebration", "episodic", ts)
    _insert_event(conn, sid, 95, "recent banquet feast celebration", "episodic", ts + 1)
    _insert_event(conn, sid, 1, "core milestone banquet feast celebration", "core", ts + 2)
    conn.commit()
    conn.close()

    hits = search_events_bm25("banquet feast celebration", session_id=sid, limit=5, current_turn=100)
    assert len(hits) >= 2
    episodic = [h for h in hits if h.get("memory_tier") == "episodic"]
    assert len(episodic) >= 2
    assert episodic[0]["turn_number"] == 95
    core_hit = next(h for h in hits if h.get("memory_tier") == "core")
    assert core_hit["turn_number"] == 1


def test_bm25_excludes_turns_after_current(mem_db):
    sid = normalize_memory_event_id("regen-cap")
    conn = sqlite3.connect(str(mem_db))
    ts = int(datetime.now().timestamp())
    _insert_event(conn, sid, 41, "I'll go get you your purple socks", "episodic", ts)
    _insert_event(conn, sid, 43, "You going to bed purple socks", "episodic", ts + 1)
    conn.commit()
    conn.close()

    hits = search_events_bm25("purple socks", session_id=sid, limit=5, current_turn=42)
    assert [h["turn_number"] for h in hits] == [41]
    later = search_events_bm25("purple socks", session_id=sid, limit=5, current_turn=43)
    assert {h["turn_number"] for h in later} == {41, 43}
