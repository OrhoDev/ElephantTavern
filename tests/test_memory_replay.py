"""Checkpoint + ese_ledger replay for event-sourced sessions."""

import json
import sqlite3
from datetime import datetime

import pytest

from engine.memory.policy import enable_event_sourced_mode
from engine.memory.replay import (
    CHECKPOINT_SCHEMA_VERSION,
    CHECKPOINT_STATE_KEYS,
    MemoryTrimError,
    apply_event_sourced_rewind,
    find_checkpoint,
    get_cached_state,
    hydrate_event_sourced_session,
    load_checkpoint_into_context,
    materialize_checkpoint_state,
    maybe_write_checkpoint,
    purge_session_memory_after_turn,
    purge_session_memory_at_turn,
    replay_session_to_context,
    seed_event_sourced_session,
    set_cached_state,
    write_checkpoint,
)
from engine.memory_store import create_entity, ensure_schema, log_event, normalize_memory_event_id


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


def test_analyst_purge_keeps_episodic_turn_searchable(mem_db):
    """Ledger rewrite must not erase the narration the next turn has to recall."""
    from engine.memory.retrieval import search_events_bm25

    ctx = _ctx("epi-keep", turn=5)
    sid = normalize_memory_event_id("epi-keep", ctx)
    log_event(sid, 4, "turn", "Earlier beat stays.")
    log_event(sid, 5, "turn", "Jordan whispered the watchword cinder-nine to Ren.")
    log_event(sid, 5, "ese_ledger", "Applied 1 ESE operation(s).")
    log_event(sid, 5, "milestone", "should drop")

    purge_session_memory_at_turn(sid, 5, preserve_episodic=True)

    conn = sqlite3.connect(str(mem_db))
    conn.row_factory = sqlite3.Row
    kept = conn.execute(
        """
        SELECT type, content FROM events
        WHERE session_id = ? AND turn_number = 5
        ORDER BY id
        """,
        (sid,),
    ).fetchall()
    prior = conn.execute(
        "SELECT COUNT(*) AS n FROM events WHERE session_id = ? AND turn_number = 4",
        (sid,),
    ).fetchone()["n"]
    conn.close()
    assert prior == 1
    assert [row["type"] for row in kept] == ["turn"]
    assert "cinder-nine" in kept[0]["content"]
    hits = search_events_bm25("watchword cinder-nine", sid, limit=5)
    blob = " ".join(str(hit.get("content") or "").replace("**", "") for hit in hits)
    assert "cinder-nine" in blob

    purge_session_memory_at_turn(sid, 5)
    assert search_events_bm25("cinder-nine", sid, limit=5) == []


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


def test_rewind_keeps_this_turn_relation_and_drops_the_next_same_second(mem_db):
    ctx = _ctx("rel-clock", turn=5)
    sid = normalize_memory_event_id("rel-clock", ctx)
    other = normalize_memory_event_id("rel-clock-other")
    conn = sqlite3.connect(str(mem_db))
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('A', 'character', 'test')")
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('B', 'character', 'test')")
    a_id = conn.execute("SELECT id FROM entities WHERE name = 'A'").fetchone()[0]
    b_id = conn.execute("SELECT id FROM entities WHERE name = 'B'").fetchone()[0]
    conn.execute(
        """
        INSERT INTO events (session_id, turn_number, type, content, created_at)
        VALUES (?, 5, 'action', 'kept', 1000)
        """,
        (sid,),
    )
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.4, 'neutral', 'analyst', ?, 1005, 5)
        """,
        (a_id, b_id, sid),
    )
    kept = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn, superseded_by
        ) VALUES (?, 'trusts', ?, 0.9, 'positive', 'analyst', ?, 1000, 6, NULL)
        """,
        (a_id, b_id, sid),
    )
    later = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("UPDATE relations SET superseded_by = ? WHERE id = ?", (later, kept))
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at
        ) VALUES (?, 'knows', ?, 0.2, 'neutral', 'analyst', ?, 1005)
        """,
        (a_id, b_id, sid),
    )
    legacy = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            created_at
        ) VALUES (?, 'met', ?, 0.2, 'neutral', 'author', 2000)
        """,
        (a_id, b_id),
    )
    authored = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.1, 'neutral', 'analyst', ?, 1000, 9)
        """,
        (a_id, b_id, other),
    )
    other_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit()
    conn.close()

    purge_session_memory_after_turn(sid, 5)

    conn = sqlite3.connect(str(mem_db))
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (later,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (legacy,)).fetchone()[0] == 0
    kept_row = conn.execute(
        "SELECT superseded_by FROM relations WHERE id = ?",
        (kept,),
    ).fetchone()
    assert kept_row is not None
    assert kept_row[0] is None
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (authored,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (other_id,)).fetchone()[0] == 1
    conn.close()


def test_purge_keeps_a_relation_written_between_turns(mem_db):
    ctx = _ctx("rel-between", turn=5)
    sid = normalize_memory_event_id("rel-between", ctx)
    conn = sqlite3.connect(str(mem_db))
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('A', 'character', 'test')")
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('B', 'character', 'test')")
    a_id = conn.execute("SELECT id FROM entities WHERE name = 'A'").fetchone()[0]
    b_id = conn.execute("SELECT id FROM entities WHERE name = 'B'").fetchone()[0]
    conn.execute(
        """
        INSERT INTO events (session_id, turn_number, type, content, created_at)
        VALUES (?, 4, 'turn', 'prior', 100)
        """,
        (sid,),
    )
    conn.execute(
        """
        INSERT INTO events (session_id, turn_number, type, content, created_at)
        VALUES (?, 5, 'turn', 'next', 200)
        """,
        (sid,),
    )
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.5, 'neutral', 'god', ?, 150, 4)
        """,
        (a_id, b_id, sid),
    )
    kept = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.8, 'positive', 'analyst', ?, 200, 5)
        """,
        (a_id, b_id, sid),
    )
    same_turn = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit()
    conn.close()

    purge_session_memory_at_turn(sid, 5, preserve_episodic=True)

    conn = sqlite3.connect(str(mem_db))
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (kept,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (same_turn,)).fetchone()[0] == 0
    conn.close()


def test_purge_at_turn_drops_relations_when_the_turn_has_no_events(mem_db):
    ctx = _ctx("rel-no-event", turn=5)
    sid = normalize_memory_event_id("rel-no-event", ctx)
    other = normalize_memory_event_id("rel-other-sess")
    conn = sqlite3.connect(str(mem_db))
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('A', 'character', 'test')")
    conn.execute("INSERT INTO entities (name, type, world_id) VALUES ('B', 'character', 'test')")
    a_id = conn.execute("SELECT id FROM entities WHERE name = 'A'").fetchone()[0]
    b_id = conn.execute("SELECT id FROM entities WHERE name = 'B'").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.4, 'neutral', 'analyst', ?, 10, 4)
        """,
        (a_id, b_id, sid),
    )
    turn4 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.9, 'positive', 'analyst', ?, 50, 5)
        """,
        (a_id, b_id, sid),
    )
    turn5 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """
        INSERT INTO relations (
            subject_id, predicate, object_id, strength, valence, source,
            session_id, created_at, source_turn
        ) VALUES (?, 'trusts', ?, 0.2, 'neutral', 'analyst', ?, 50, 5)
        """,
        (a_id, b_id, other),
    )
    other_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit()
    conn.close()

    purge_session_memory_at_turn(sid, 5)

    conn = sqlite3.connect(str(mem_db))
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (turn5,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (turn4,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM relations WHERE id = ?", (other_id,)).fetchone()[0] == 1
    conn.close()


def test_hydrate_after_purge_does_not_restore_the_pre_purge_snapshot(mem_db):
    ctx = _ctx("cache-anchor", turn=0)
    ctx["scene"] = "origin"
    ctx["characters"][0]["state"]["stats"]["hp"] = 100
    seed_event_sourced_session(ctx, turn_number=0)
    ctx["turn_count"] = 5
    ctx["scene"] = "from-sqlite"
    ctx["characters"][0]["state"]["stats"]["hp"] = 40
    write_checkpoint(ctx, turn_number=5)
    sid = normalize_memory_event_id("cache-anchor", ctx)
    set_cached_state(
        sid,
        3,
        {
            "scene": "kept-three",
            "turn_count": 3,
            "schema_version": CHECKPOINT_SCHEMA_VERSION,
        },
    )

    loaded = _ctx("cache-anchor", turn=5)
    first = hydrate_event_sourced_session(loaded, save_session_id="cache-anchor", target_turn=5)
    assert first.get("cache_hit") is False
    assert loaded["scene"] == "from-sqlite"
    assert loaded["characters"][0]["state"]["stats"]["hp"] == 40

    purge_session_memory_at_turn(sid, 5)
    assert get_cached_state(sid, 5) is None
    assert get_cached_state(sid, 3)["scene"] == "kept-three"

    again = _ctx("cache-anchor", turn=5)
    again["scene"] = "untouched"
    again["characters"][0]["state"]["stats"]["hp"] = 1
    second = hydrate_event_sourced_session(again, save_session_id="cache-anchor", target_turn=5)
    assert second.get("cache_hit") is not True
    assert again["scene"] == "origin"
    hero = next(c for c in again["characters"] if c["name"] == "Hero")
    assert hero["state"]["stats"]["hp"] == 100


def test_rewind_hydrate_does_not_return_the_cached_anchor(mem_db):
    ctx = _ctx("cache-rewind", turn=5)
    ctx["scene"] = "from-sqlite"
    ctx["characters"][0]["state"]["stats"]["hp"] = 40
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=5)
    sid = normalize_memory_event_id("cache-rewind", ctx)
    set_cached_state(
        sid,
        5,
        {
            "scene": "from-cache",
            "characters": [
                {"name": "Hero", "character_id": "hero", "state": {"stats": {"hp": 1}}}
            ],
            "turn_count": 5,
            "schema_version": CHECKPOINT_SCHEMA_VERSION,
        },
    )
    set_cached_state(
        sid,
        3,
        {"scene": "kept-three", "turn_count": 3, "schema_version": CHECKPOINT_SCHEMA_VERSION},
    )

    fresh = _ctx("cache-rewind", turn=5)
    out = apply_event_sourced_rewind(fresh, save_session_id="cache-rewind", target_turn=5)
    assert out.get("cache_hit") is not True
    assert fresh["scene"] == "from-sqlite"
    hero = next(c for c in fresh["characters"] if c["name"] == "Hero")
    assert hero["state"]["stats"]["hp"] == 40
    assert get_cached_state(sid, 3)["scene"] == "kept-three"


def test_hydrate_does_not_cache_when_vitals_push_fails(mem_db, monkeypatch):
    ctx = _ctx("push-fail", turn=2)
    ctx["scene"] = "yard"
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=2)
    sid = normalize_memory_event_id("push-fail", ctx)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("mirror down")

    monkeypatch.setattr("engine.memory_store.push_state_to_db", _boom)
    fresh = _ctx("push-fail", turn=2)
    out = hydrate_event_sourced_session(fresh, save_session_id="push-fail", target_turn=2)
    assert out.get("push_state_failed") is True
    assert out.get("cache_hit") is False
    assert "mirror down" in str(out.get("push_state_error") or "")
    assert get_cached_state(sid, 2) is None


def _plant_attribute(db_path, *, entity_id, session_id, turn, key, value="kept"):
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            """
            INSERT INTO attributes (
                entity_id, key, value, value_type, confidence, source,
                session_id, turn_number, created_at
            ) VALUES (?, ?, ?, 'str', 1.0, 'analyst', ?, ?, 1)
            """,
            (int(entity_id), key, value, int(session_id), int(turn)),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _row_exists(db_path, table, row_id) -> bool:
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (int(row_id),)).fetchone()
        return row is not None
    finally:
        conn.close()


def test_replay_without_checkpoint_does_not_delete_attribute_rows(mem_db):
    """A missing checkpoint replays from events. It does not wipe attributes."""
    ctx = _ctx("replay-nocheck", turn=4)
    sid = normalize_memory_event_id("replay-nocheck", ctx)
    other = normalize_memory_event_id("other-sess", _ctx("other-sess", turn=4))
    eid = create_entity("Hero", "character", world_id="test")
    own_early = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=2, key="status.early")
    own_late = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=6, key="status.late")
    other_late = _plant_attribute(
        mem_db, entity_id=eid, session_id=other, turn=6, key="status.other"
    )
    assert find_checkpoint(sid, 4) is None

    inspected = _ctx("replay-nocheck", turn=4)
    read = replay_session_to_context(inspected, 4, save_session_id="replay-nocheck", persist=False)
    assert read["checkpoint_turn"] == 0
    assert _row_exists(mem_db, "attributes", own_early)
    assert _row_exists(mem_db, "attributes", own_late)
    assert _row_exists(mem_db, "attributes", other_late)

    persisted = _ctx("replay-nocheck", turn=4)
    replay_session_to_context(persisted, 4, save_session_id="replay-nocheck", persist=True)
    assert _row_exists(mem_db, "attributes", own_early)
    assert _row_exists(mem_db, "attributes", own_late)
    assert _row_exists(mem_db, "attributes", other_late)


def test_hydrate_read_does_not_persist_or_wipe_attributes(mem_db, monkeypatch):
    pushes = []
    monkeypatch.setattr(
        "engine.memory_store.push_state_to_db",
        lambda *args, **kwargs: pushes.append(args),
    )
    ctx = _ctx("hydrate-read", turn=4)
    sid = normalize_memory_event_id("hydrate-read", ctx)
    eid = create_entity("Hero", "character", world_id="test")
    attr_id = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=4, key="status.mood")
    fresh = _ctx("hydrate-read", turn=4)
    out = hydrate_event_sourced_session(
        fresh,
        save_session_id="hydrate-read",
        target_turn=4,
        persist=False,
    )
    assert out.get("skipped") is not True
    assert pushes == []
    assert get_cached_state(sid, 4) is None
    assert _row_exists(mem_db, "attributes", attr_id)
    conn = sqlite3.connect(str(mem_db))
    try:
        loads = conn.execute(
            "SELECT load_count FROM session_memory_stats WHERE session_id = ?",
            (sid,),
        ).fetchone()
    finally:
        conn.close()
    assert loads is None or int(loads[0] or 0) == 0


def test_rewind_without_checkpoint_trims_only_rows_after_the_horizon(mem_db):
    ctx = _ctx("horizon", turn=8)
    sid = normalize_memory_event_id("horizon", ctx)
    other = normalize_memory_event_id("horizon-other", _ctx("horizon-other", turn=8))
    eid = create_entity("Hero", "character", world_id="test")
    kept = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=3, key="status.kept")
    anchor = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=4, key="status.anchor")
    later = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=8, key="status.later")
    foreign = _plant_attribute(
        mem_db, entity_id=eid, session_id=other, turn=8, key="status.foreign"
    )
    assert find_checkpoint(sid, 4) is None

    fresh = _ctx("horizon", turn=8)
    out = apply_event_sourced_rewind(fresh, save_session_id="horizon", target_turn=4)
    assert out.get("skipped") is not True
    assert _row_exists(mem_db, "attributes", kept)
    assert _row_exists(mem_db, "attributes", anchor)
    assert not _row_exists(mem_db, "attributes", later)
    assert _row_exists(mem_db, "attributes", foreign)


def test_failed_rewind_leaves_forward_rows_in_place(mem_db, monkeypatch):
    ctx = _ctx("rewind-fail-rows", turn=20)
    sid = normalize_memory_event_id("rewind-fail-rows", ctx)
    eid = create_entity("Hero", "character", world_id="test")
    early = log_event(sid, 12, "action", "anchor beat")
    forward = log_event(sid, 20, "action", "later beat")
    early_attr = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=12, key="status.early")
    late_attr = _plant_attribute(mem_db, entity_id=eid, session_id=sid, turn=20, key="status.late")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("replay broke")

    monkeypatch.setattr("engine.memory.replay.replay_events", _boom)
    fresh = _ctx("rewind-fail-rows", turn=20)
    with pytest.raises(RuntimeError, match="replay broke"):
        apply_event_sourced_rewind(fresh, save_session_id="rewind-fail-rows", target_turn=12)
    assert _row_exists(mem_db, "events", early)
    assert _row_exists(mem_db, "events", forward)
    assert _row_exists(mem_db, "attributes", early_attr)
    assert _row_exists(mem_db, "attributes", late_attr)


def test_rewind_push_failure_does_not_drop_forward_rows(mem_db, monkeypatch):
    ctx = _ctx("rewind-push", turn=8)
    sid = normalize_memory_event_id("rewind-push", ctx)
    forward = log_event(sid, 8, "action", "still ahead")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("mirror down")

    monkeypatch.setattr("engine.memory_store.push_state_to_db", _boom)
    fresh = _ctx("rewind-push", turn=8)
    with pytest.raises(RuntimeError, match="mirror down"):
        apply_event_sourced_rewind(fresh, save_session_id="rewind-push", target_turn=4)
    assert _row_exists(mem_db, "events", forward)


def test_rewind_trim_failure_keeps_forward_rows(mem_db, monkeypatch):
    ctx = _ctx("rewind-trim", turn=8)
    ctx["scene"] = "kept"
    seed_event_sourced_session(ctx, turn_number=0)
    ctx["turn_count"] = 4
    write_checkpoint(ctx, turn_number=4)
    sid = normalize_memory_event_id("rewind-trim", ctx)
    forward = log_event(sid, 8, "action", "not trimmed yet")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("archive trim failed")

    monkeypatch.setattr("engine.memory.archive.purge_archive_after_turn", _boom)
    fresh = _ctx("rewind-trim", turn=8)
    with pytest.raises(MemoryTrimError, match="could not be trimmed"):
        apply_event_sourced_rewind(fresh, save_session_id="rewind-trim", target_turn=4)
    assert _row_exists(mem_db, "events", forward)


def _director_state() -> dict:
    return {
        "session_itinerary": [{"id": "diner", "label": "Diner", "status": "pending"}],
        "session_locations": [{"name": "The Diner"}],
        "session_commitments": [{"who": "Ren", "what": "meet at dusk", "status": "open"}],
        "music_mood": "social",
        "session_staged_npcs": ["Ren"],
    }


def test_checkpoint_round_trip_keeps_occupancy_site_stamp(mem_db):
    assert "_encounter_last_location" in CHECKPOINT_STATE_KEYS
    assert "_encounter_state" in CHECKPOINT_STATE_KEYS
    ctx = _ctx("occupancy-rt", turn=4)
    ctx["_encounter_last_location"] = "embermarket"
    ctx["_encounter_state"] = {"location": "Ember Market", "site": "embermarket", "turn": 4}
    snap = materialize_checkpoint_state(ctx)
    assert snap["_encounter_last_location"] == "embermarket"
    blank = _ctx("occupancy-rt", turn=4)
    blank["_encounter_last_location"] = "crossinggate"
    load_checkpoint_into_context(snap, blank)
    assert blank["_encounter_last_location"] == "embermarket"
    assert blank["_encounter_state"]["site"] == "embermarket"

    missing = _ctx("occupancy-rt", turn=4)
    missing["_encounter_last_location"] = "embermarket"
    load_checkpoint_into_context({"scene": "Ember Market"}, missing)
    assert "_encounter_last_location" not in missing


def test_checkpoint_round_trip_keeps_director_state(mem_db):
    """Director keys that a full turn snapshot already keeps survive a checkpoint."""
    for key in (
        "session_itinerary",
        "session_locations",
        "session_commitments",
        "music_mood",
        "session_staged_npcs",
    ):
        assert key in CHECKPOINT_STATE_KEYS
    for key in ("history", "narration", "retrieval"):
        assert key not in CHECKPOINT_STATE_KEYS

    director = _director_state()
    ctx = _ctx("director-rt", turn=3)
    ctx.update(director)
    ctx["history"] = [{"role": "assistant", "content": "The door opens."}]
    ctx["retrieval"] = ["untrusted snippet"]
    snap = materialize_checkpoint_state(ctx)
    for key, value in director.items():
        assert snap[key] == value
    assert "history" not in snap
    assert "retrieval" not in snap

    blank = _ctx("director-rt", turn=3)
    blank["music_mood"] = "combat"
    blank["session_itinerary"] = [{"id": "later", "label": "Later"}]
    blank["session_locations"] = [{"name": "Alley"}]
    blank["session_commitments"] = [{"what": "later promise"}]
    blank["session_staged_npcs"] = ["Other"]
    load_checkpoint_into_context(snap, blank)
    for key, value in director.items():
        assert blank[key] == value

    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=3)
    fresh = _ctx("director-rt", turn=3)
    fresh["music_mood"] = "combat"
    fresh["session_locations"] = [{"name": "Alley"}]
    out = replay_session_to_context(fresh, 3, save_session_id="director-rt", persist=False)
    assert out["checkpoint_turn"] == 3
    for key, value in director.items():
        assert fresh[key] == value

    loaded = _ctx("director-rt", turn=3)
    loaded["session_staged_npcs"] = ["Other"]
    hydrate_event_sourced_session(loaded, save_session_id="director-rt", target_turn=3, persist=False)
    for key, value in director.items():
        assert loaded[key] == value

    later = _ctx("director-rt", turn=5)
    later.update({
        "session_itinerary": [{"id": "later", "label": "Later"}],
        "session_locations": [{"name": "Alley"}],
        "session_commitments": [{"what": "later promise"}],
        "music_mood": "combat",
        "session_staged_npcs": ["Other"],
    })
    apply_event_sourced_rewind(later, save_session_id="director-rt", target_turn=3)
    for key, value in director.items():
        assert later[key] == value


def test_old_checkpoint_does_not_erase_director_state(mem_db):
    ctx = _ctx("old-director", turn=2)
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=2)
    fresh = _ctx("old-director", turn=2)
    kept = _director_state()
    fresh.update(kept)
    replay_session_to_context(fresh, 2, save_session_id="old-director", persist=False)
    for key, value in kept.items():
        assert fresh[key] == value


def test_checkpoint_cache_does_not_cross_database_files(mem_db, tmp_path, monkeypatch):
    """A snapshot cached for one engine.db must not hydrate another file."""
    memory_id = "cache-db-a"
    ctx = _ctx(memory_id, turn=2)
    ctx["scene"] = "from-first-db"
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=2)
    loaded = _ctx(memory_id, turn=2)
    first = hydrate_event_sourced_session(
        loaded, save_session_id=memory_id, target_turn=2, persist=True
    )
    assert first.get("cache_hit") is False
    assert loaded["scene"] == "from-first-db"

    other = tmp_path / "other.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", other)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    fresh = _ctx(memory_id, turn=2)
    fresh["scene"] = "untouched"
    second = hydrate_event_sourced_session(
        fresh, save_session_id=memory_id, target_turn=2, persist=False
    )
    assert second.get("cache_hit") is not True
    assert fresh["scene"] != "from-first-db"


def test_hydrate_and_rewind_keep_existing_memory_session_id(mem_db):
    """A file save id must not replace the id graph and export rows were stored under."""
    from engine.memory.attributes import get_active_attributes
    from engine.memory.identity import coerce_scoped_session_id
    from engine.memory.transfer import dump_session_memory_graph

    memory_id = "6f1e8c2a-9b34-4d5e-8a11-0c2d3e4f5a6b"
    file_id = "ashfall_gate_save"
    assert normalize_memory_event_id(memory_id) != normalize_memory_event_id(file_id)

    ctx = _ctx(memory_id, turn=2)
    ctx["scene"] = "kept-site"
    ctx.update(_director_state())
    seed_event_sourced_session(ctx, turn_number=0)
    write_checkpoint(ctx, turn_number=2)
    bound = int(ctx["memory_event_id"])
    assert bound == normalize_memory_event_id(memory_id)
    eid = create_entity("Ren", "character", world_id="test")
    _plant_attribute(
        mem_db, entity_id=eid, session_id=bound, turn=2, key="mood.kept", value="steady"
    )
    log_event(bound, 2, "milestone", "lineage under the memory id", is_milestone=True)

    fresh = _ctx(memory_id, turn=2)
    fresh.pop("memory_event_id", None)
    fresh["scene"] = "wrong"
    hydrate_event_sourced_session(fresh, save_session_id=file_id, target_turn=2, persist=False)
    assert fresh["memory_session_id"] == memory_id
    assert fresh["memory_event_id"] == bound
    assert fresh["scene"] == "kept-site"
    assert fresh["music_mood"] == "social"
    scoped = coerce_scoped_session_id(fresh["memory_session_id"])
    assert scoped == bound
    assert get_active_attributes(eid, session_id=scoped)["mood.kept"] == "steady"
    exported = dump_session_memory_graph(dict(fresh))
    assert any(row.get("key") == "mood.kept" for row in exported["attributes"])
    assert exported["checkpoints"]
    assert any(row.get("content") == "lineage under the memory id" for row in exported["events"])

    preset = _ctx(memory_id, turn=2)
    preset["memory_event_id"] = bound
    hydrate_event_sourced_session(preset, save_session_id=file_id, target_turn=2, persist=False)
    assert preset["memory_session_id"] == memory_id
    assert preset["memory_event_id"] == bound

    rewound = _ctx(memory_id, turn=4)
    rewound.pop("memory_event_id", None)
    rewound["scene"] = "later"
    apply_event_sourced_rewind(rewound, save_session_id=file_id, target_turn=2)
    assert rewound["memory_session_id"] == memory_id
    assert rewound["memory_event_id"] == bound
    assert rewound["scene"] == "kept-site"
    assert coerce_scoped_session_id(rewound["memory_session_id"]) == bound


def test_hydrate_binds_file_id_only_when_memory_id_is_absent(mem_db):
    fresh = {
        "memory_mode": "event_sourced",
        "turn_count": 1,
        "characters": [],
        "scene": "yard",
        "world": "test",
        "event_log": [],
    }
    out = hydrate_event_sourced_session(fresh, save_session_id="file-new", target_turn=1, persist=False)
    assert out.get("skipped") is not True
    assert fresh["memory_session_id"] == "file-new"
    assert fresh["memory_event_id"] == normalize_memory_event_id("file-new")


def test_hydrate_mints_a_memory_id_when_neither_id_is_set(mem_db):
    fresh = {
        "memory_mode": "event_sourced",
        "turn_count": 0,
        "characters": [],
        "scene": "yard",
        "world": "test",
    }
    out = hydrate_event_sourced_session(fresh, save_session_id="", target_turn=0, persist=False)
    assert out.get("skipped") is not True
    minted = str(fresh.get("memory_session_id") or "").strip()
    assert minted
    assert fresh["memory_event_id"] == normalize_memory_event_id(minted)


def test_rewind_mints_a_memory_id_when_neither_id_is_set(mem_db):
    fresh = {
        "memory_mode": "event_sourced",
        "turn_count": 0,
        "characters": [],
        "scene": "yard",
        "world": "test",
    }
    out = apply_event_sourced_rewind(fresh, save_session_id="", target_turn=0)
    assert out.get("skipped") is not True
    minted = str(fresh.get("memory_session_id") or "").strip()
    assert minted
    assert int(fresh["memory_event_id"]) == normalize_memory_event_id(minted)


def test_a_rebuilt_story_keeps_the_damage_that_was_rolled(mem_db):
    from engine.ese_apply import apply_ese_ops

    live = _ctx("rolled", turn=0)
    seed_event_sourced_session(live, turn_number=0)
    sid = normalize_memory_event_id("rolled", live)
    for turn in range(1, 7):
        live["turn_count"] = turn
        hit = {"type": "vitals_delta", "entity": "Hero", "impact_severity": "minor", "hp_rolled": -99,
               "ce_delta": 0, "committed": True}
        apply_ese_ops([hit], live, session_id=sid, turn_number=turn, persist_changes=True)
    hp = live["characters"][0]["state"]["stats"]["hp"]
    assert 100 - 6 * 8 <= hp <= 100 - 6 * 3, "a number from the model is ignored"

    for _ in range(3):
        again = _ctx("rolled", turn=6)
        out = replay_session_to_context(again, 6, save_session_id="rolled", persist=False)
        assert out["events_replayed"] == 6
        assert again["characters"][0]["state"]["stats"]["hp"] == hp
