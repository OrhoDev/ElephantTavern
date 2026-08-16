"""Branch memory clone copies events and attributes through the fork turn."""

import sqlite3
from datetime import datetime

import pytest

from engine.memory_store import clone_session_memory_upto, ensure_schema, normalize_memory_event_id


@pytest.fixture()
def mem_db(tmp_path, monkeypatch):
    db_path = tmp_path / "mem.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return db_path


def test_clone_session_memory_upto_events_and_attributes(mem_db):
    parent_id = normalize_memory_event_id("parent")
    branch_id = normalize_memory_event_id("branch")
    conn = sqlite3.connect(str(mem_db))
    conn.row_factory = sqlite3.Row
    ts = int(datetime.now().timestamp())
    conn.execute("INSERT INTO entities (id, name, type, active, created_at, updated_at, world_id) VALUES (1, 'Hero', 'character', 1, ?, ?, 'test')", (ts, ts))
    conn.execute(
        """INSERT INTO events (session_id, turn_number, type, content, created_at)
           VALUES (?, 1, 'action', 'said hi', ?)""",
        (parent_id, ts),
    )
    conn.execute(
        """INSERT INTO events (session_id, turn_number, type, content, created_at)
           VALUES (?, 2, 'action', 'said bye', ?)""",
        (parent_id, ts + 1),
    )
    conn.execute(
        """INSERT INTO attributes
           (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at)
           VALUES (1, 'vitals.hp', '100', 'int', 1.0, 'analyst', ?, 1, ?)""",
        (parent_id, ts),
    )
    conn.execute(
        """INSERT INTO attributes
           (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at)
           VALUES (1, 'vitals.hp', '80', 'int', 1.0, 'analyst', ?, 2, ?)""",
        (parent_id, ts + 1),
    )
    conn.commit()
    conn.close()

    clone_session_memory_upto("parent", "branch", 1)

    conn = sqlite3.connect(str(mem_db))
    ev_count = conn.execute("SELECT COUNT(*) FROM events WHERE session_id = ?", (branch_id,)).fetchone()[0]
    assert ev_count == 1
    hp_rows = conn.execute(
        "SELECT value FROM attributes WHERE session_id = ? AND key = 'vitals.hp'",
        (branch_id,),
    ).fetchall()
    assert len(hp_rows) == 1
    assert hp_rows[0][0] == "100"
    conn.close()
