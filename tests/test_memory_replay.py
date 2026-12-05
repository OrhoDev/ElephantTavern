"""Checkpoint + ese_ledger replay for event-sourced sessions."""

import json
import sqlite3
from datetime import datetime

import pytest

from engine.memory.policy import enable_event_sourced_mode
from engine.memory.replay import (
    CHECKPOINT_SCHEMA_VERSION,
    fetch_ese_events,
    find_checkpoint,
    hydrate_event_sourced_session,
    hydrate_event_sourced_session,
    maybe_write_checkpoint,
    purge_session_memory_after_turn,
    purge_session_memory_at_turn,
    replay_session_to_context,
    resolve_lineage_segments,
    seed_event_sourced_session,
    write_checkpoint,
    LineageSegment,
)
from engine.memory_store import ensure_schema, log_event, normalize_memory_event_id


@pytest.fixture()
def mem_db(tmp_path, monkeypatch):
    db_path = tmp_path / "mem.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return db_path


def _ctx(session_id: str = "sess-replay", *, turn: int = 0) -> dict:
    ctx = {
        "memory_session_id": session_id,
        "memory_mode": "event_sourced",
        "turn_count": turn,
        "characters": [{"name": "Hero", "character_id": "hero", "state": {"stats": {"hp": 100}}}],
        "scene": "test",
        "combat_active": False,
        "chrono": {},
        "global_inventory": [],
        "world_state": "",
        "nce_active": [],
        "nce_muted_entries": {},
        "event_log": [],
        "world": "test",
    }
    enable_event_sourced_mode(ctx)
    return ctx


def test_planted_inventory_status_and_clock_survive_reload(mem_db):
    """Dense checkpoints are the state carrier. A reload at that turn must keep them."""
    ctx = _ctx("planted-facts", turn=3)
    hero = ctx["characters"][0]
    hero["state"]["inventory"] = ["brass key"]
    hero["state"]["status_effects"] = {"Soaked": 2}
    ctx["chrono"] = {"enabled": True, "day": 4, "minutes": 870}
    ctx["global_inventory"] = ["lantern"]
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=3)

    fresh = _ctx("planted-facts", turn=3)
    fresh["characters"] = [{"name": "Hero", "character_id": "hero", "state": {"stats": {"hp": 1}}}]
    fresh["chrono"] = {}
    fresh["global_inventory"] = []
    out = replay_session_to_context(fresh, 3, save_session_id="planted-facts", persist=False)
    assert out["checkpoint_turn"] == 3
    restored = next(c for c in fresh["characters"] if c["name"] == "Hero")
    assert "brass key" in restored["state"]["inventory"]
    assert restored["state"]["status_effects"]["Soaked"] == 2
    assert fresh["chrono"]["day"] == 4
    assert fresh["chrono"]["minutes"] == 870
    assert fresh["global_inventory"] == ["lantern"]


def test_checkpoint_and_short_replay(mem_db):
    ctx = _ctx("sess-replay", turn=50)
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=50)

    sid = normalize_memory_event_id("sess-replay", ctx)
    ts = int(datetime.now().timestamp())
    conn = sqlite3.connect(str(mem_db))
    conn.execute(
        """INSERT INTO events (session_id, turn_number, type, content, extractions_json, created_at)
           VALUES (?, 51, 'ese_ledger', 'ops', ?, ?)""",
        (
            sid,
            json.dumps(
                {
                    "ese_ops": [
                        {
                            "type": "vitals_delta",
                            "entity": "Hero",
                            "impact_severity": "major",
                            "committed": True,
                        }
                    ]
                }
            ),
            ts,
        ),
    )
    conn.commit()
    conn.close()

    ctx55 = _ctx("sess-replay", turn=55)
    out = replay_session_to_context(ctx55, 55, save_session_id="sess-replay", persist=True)
    assert out["checkpoint_turn"] == 50
    assert out["events_replayed"] == 1
    hero = next(c for c in ctx55["characters"] if c["name"] == "Hero")
    assert hero["state"]["stats"]["hp"] < 100


def test_stale_checkpoint_schema_skipped(mem_db):
    ctx = _ctx("stale-cp", turn=10)
    sid = normalize_memory_event_id("stale-cp", ctx)
    conn = sqlite3.connect(str(mem_db))
    conn.execute(
        """INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at)
           VALUES (?, 10, 0, ?, ?)""",
        (sid, json.dumps({"characters": [], "turn_count": 10}), int(datetime.now().timestamp())),
    )
    conn.commit()
    conn.close()
    assert find_checkpoint(sid, 10) is None


def test_rewind_purge_forward_events(mem_db):
    ctx = _ctx("rewind-sess", turn=80)
    sid = normalize_memory_event_id("rewind-sess", ctx)
    ts = int(datetime.now().timestamp())
    conn = sqlite3.connect(str(mem_db))
    for turn in (40, 50, 60, 70):
        conn.execute(
            "INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (sid, turn, CHECKPOINT_SCHEMA_VERSION, json.dumps({"turn_count": turn}), ts + turn),
        )
        conn.execute(
            "INSERT INTO events (session_id, turn_number, type, content, created_at) VALUES (?, ?, 'action', ?, ?)",
            (sid, turn, f"turn {turn}", ts + turn),
        )
    conn.commit()
    conn.close()

    purge_session_memory_after_turn(sid, 40)
    conn = sqlite3.connect(str(mem_db))
    ev_count = conn.execute("SELECT COUNT(*) FROM events WHERE session_id = ?", (sid,)).fetchone()[0]
    cp_count = conn.execute(
        "SELECT COUNT(*) FROM checkpoints WHERE session_id = ? AND turn_number > 40",
        (sid,),
    ).fetchone()[0]
    conn.close()
    assert ev_count == 1
    assert cp_count == 0


def test_purge_session_memory_at_turn_replaces_same_turn_only(mem_db):
    ctx = _ctx("at-turn-sess", turn=5)
    sid = normalize_memory_event_id("at-turn-sess", ctx)
    ts = int(datetime.now().timestamp())
    conn = sqlite3.connect(str(mem_db))
    conn.row_factory = sqlite3.Row
    # Prior turn stays.
    conn.execute(
        "INSERT INTO events (session_id, turn_number, type, content, created_at) VALUES (?, 4, 'action', 'prior', ?)",
        (sid, ts),
    )
    conn.execute(
        "INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at) VALUES (?, 4, ?, ?, ?)",
        (sid, CHECKPOINT_SCHEMA_VERSION, json.dumps({"turn_count": 4}), ts),
    )
    # Turn 5 draft A: mood + milestone + checkpoint.
    conn.execute(
        "INSERT INTO entities (name, type, world_id) VALUES ('Ren Carver', 'character', 'test')",
    )
    eid = conn.execute("SELECT id FROM entities WHERE name = 'Ren Carver'").fetchone()[0]
    cur = conn.execute(
        """
        INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at)
        VALUES (?, 'status.mood', 'annoyed', 'str', 1.0, 'analyst', ?, 5, ?)
        """,
        (eid, sid, ts + 1),
    )
    mood_a = cur.lastrowid
    conn.execute(
        "INSERT INTO events (session_id, turn_number, type, content, created_at) VALUES (?, 5, 'milestone', 'A only', ?)",
        (sid, ts + 1),
    )
    conn.execute(
        "INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at) VALUES (?, 5, ?, ?, ?)",
        (sid, CHECKPOINT_SCHEMA_VERSION, json.dumps({"turn_count": 5}), ts + 1),
    )
    conn.commit()
    conn.close()

    purge_session_memory_at_turn(sid, 5)
    conn = sqlite3.connect(str(mem_db))
    conn.row_factory = sqlite3.Row
    assert conn.execute(
        "SELECT COUNT(*) FROM events WHERE session_id = ? AND turn_number = 5",
        (sid,),
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM events WHERE session_id = ? AND turn_number = 4",
        (sid,),
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM checkpoints WHERE session_id = ? AND turn_number = 5",
        (sid,),
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM checkpoints WHERE session_id = ? AND turn_number = 4",
        (sid,),
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM attributes WHERE id = ?",
        (mood_a,),
    ).fetchone()[0] == 0
    conn.close()


def test_maybe_write_checkpoint_interval(mem_db, monkeypatch):
    ctx = _ctx("interval-sess", turn=50)
    sid = normalize_memory_event_id("interval-sess", ctx)
    monkeypatch.setattr("engine.memory.replay.get_checkpoint_interval", lambda _eid: 50)
    assert maybe_write_checkpoint(ctx) is True
    assert find_checkpoint(sid, 50) is not None
    ctx["turn_count"] = 51
    assert maybe_write_checkpoint(ctx) is False


def test_pending_turn_survives_event_sourced_hydrate(mem_db):
    ctx = _ctx("pending-sess", turn=3)
    ctx["_pending_turn"] = {
        "user_input": "open the door",
        "narration": "The door yields.",
        "turn_number": 3,
    }
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=3)

    fresh = _ctx("pending-sess", turn=3)
    assert "_pending_turn" not in fresh
    hydrate_event_sourced_session(fresh, save_session_id="pending-sess", target_turn=3)
    pending = fresh.get("_pending_turn") or {}
    assert pending.get("narration") == "The door yields."
    assert pending.get("user_input") == "open the door"


def test_hydrate_without_pending_clears_stale_pending(mem_db):
    ctx = _ctx("clear-pending", turn=2)
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=2)

    fresh = _ctx("clear-pending", turn=2)
    fresh["_pending_turn"] = {"narration": "stale"}
    hydrate_event_sourced_session(fresh, save_session_id="clear-pending", target_turn=2)
    assert not fresh.get("_pending_turn")


def test_purge_at_turn_drops_embedding_and_agenda_fk_children(mem_db):
    from engine.sqlite_connect import connect_sqlite

    ctx = _ctx("fk-purge", turn=5)
    sid = normalize_memory_event_id("fk-purge", ctx)
    eid = log_event(sid, 5, "milestone", "draft A", is_milestone=True)
    conn = connect_sqlite(mem_db)
    conn.execute(
        "INSERT INTO event_embeddings (event_id, embedding, model, created_at) VALUES (?, ?, ?, ?)",
        (eid, b"\x00" * 8, "test", 1),
    )
    conn.execute(
        "INSERT INTO agendas (goal, triggered_by, created_at) VALUES (?, ?, ?)",
        ("wait", eid, 1),
    )
    conn.commit()
    conn.close()

    purge_session_memory_at_turn(sid, 5)

    conn = sqlite3.connect(str(mem_db))
    assert conn.execute("SELECT COUNT(*) FROM events WHERE id = ?", (eid,)).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM event_embeddings WHERE event_id = ?", (eid,)
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT triggered_by FROM agendas WHERE goal = 'wait'"
    ).fetchone()[0] is None
    conn.close()


def test_purge_at_turn_clears_relation_supersede_fk(mem_db):
    from engine.sqlite_connect import connect_sqlite

    ctx = _ctx("rel-fk", turn=5)
    sid = normalize_memory_event_id("rel-fk", ctx)
    conn = connect_sqlite(mem_db)
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('A', 'character', 'test')")
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('B', 'character', 'test')")
    a_id = conn.execute("SELECT id FROM entities WHERE name = 'A'").fetchone()[0]
    b_id = conn.execute("SELECT id FROM entities WHERE name = 'B'").fetchone()[0]
    conn.execute(
        """
        INSERT INTO events (session_id, turn_number, type, content, created_at)
        VALUES (?, 5, 'ese_ledger', 'ops', 200)
        """,
        (sid,),
    )
    cur = conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at
        ) VALUES (?, 'trusts', ?, 0.5, 'neutral', 'analyst', ?, 100)
        """,
        (a_id, b_id, sid),
    )
    old_id = cur.lastrowid
    cur = conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at
        ) VALUES (?, 'trusts', ?, 0.8, 'positive', 'analyst', ?, 200)
        """,
        (a_id, b_id, sid),
    )
    new_id = cur.lastrowid
    conn.execute("UPDATE relations SET superseded_by = ? WHERE id = ?", (new_id, old_id))
    conn.commit()
    conn.close()

    purge_session_memory_at_turn(sid, 5)

    conn = sqlite3.connect(str(mem_db))
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (new_id,)).fetchone()[0] == 0
    row = conn.execute("SELECT superseded_by FROM relations WHERE id = ?", (old_id,)).fetchone()
    assert row is not None
    assert row[0] is None
    conn.close()
