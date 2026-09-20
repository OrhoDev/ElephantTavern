"""Copy-on-write branch lineage resolution and replay segments."""

import json
import sqlite3
from datetime import datetime

import pytest

from engine.memory.policy import enable_event_sourced_mode
from engine.memory.replay import (
    CHECKPOINT_SCHEMA_VERSION,
    resolve_lineage_segments,
    replay_session_to_context,
)
from engine.memory_store import ensure_schema, normalize_memory_event_id
from engine.session_store import persist_session, resolve_session_lineage


@pytest.fixture()
def stores(tmp_path, monkeypatch):
    sess_db = tmp_path / "sessions.db"
    mem_db = tmp_path / "mem.db"
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", mem_db)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return tmp_path


def _persist_branch(stores, session_id: str, parent_id: str | None, fork_turn: int, turn_count: int):
    ctx = {
        "memory_session_id": session_id,
        "memory_mode": "event_sourced",
        "turn_count": turn_count,
        "characters": [],
        "scene": "test",
        "parent_session_id": parent_id,
        "fork_turn_number": fork_turn if parent_id else None,
    }
    enable_event_sourced_mode(ctx)
    meta = {
        "session_id": session_id,
        "world": "test",
        "memory_mode": "event_sourced",
        "parent_session_id": parent_id,
        "fork_turn_number": fork_turn if parent_id else None,
        "branch_point_turn": fork_turn if parent_id else None,
        "turn_count": turn_count,
        "label": session_id,
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }
    persist_session({"metadata": meta, "context": ctx, "turn_log": []})


def test_resolve_session_lineage_three_levels(stores):
    _persist_branch(stores, "root", None, 0, 100)
    _persist_branch(stores, "branch_b", "root", 30, 60)
    _persist_branch(stores, "branch_c", "branch_b", 45, 50)

    rows = resolve_session_lineage("branch_c")
    assert len(rows) == 3
    ordered = sorted(rows, key=lambda r: int(r.get("depth") or 0), reverse=True)
    assert ordered[0]["session_id"] == "root"
    assert ordered[1]["session_id"] == "branch_b"
    assert ordered[2]["session_id"] == "branch_c"
    assert int(ordered[1]["fork_turn_number"]) == 30
    assert int(ordered[2]["fork_turn_number"]) == 45


def test_lineage_segments_turn_ranges(stores):
    _persist_branch(stores, "root", None, 0, 100)
    _persist_branch(stores, "branch_b", "root", 30, 60)
    _persist_branch(stores, "branch_c", "branch_b", 45, 50)

    ctx = {"memory_session_id": "branch_c", "memory_mode": "event_sourced", "turn_count": 50}
    enable_event_sourced_mode(ctx)
    segments = resolve_lineage_segments("branch_c", ctx, target_turn=50)
    assert len(segments) == 3
    assert segments[0].turn_start == 1 and segments[0].turn_end == 30
    assert segments[1].turn_start == 31 and segments[1].turn_end == 45
    assert segments[2].turn_start == 46 and segments[2].turn_end == 50


def test_branch_replay_reads_ancestor_events(stores):
    root_ctx = {
        "memory_session_id": "root",
        "memory_mode": "event_sourced",
        "turn_count": 30,
        "characters": [{"name": "Hero", "character_id": "hero", "state": {"stats": {"hp": 100}}}],
        "scene": "test",
    }
    enable_event_sourced_mode(root_ctx)
    root_eid = normalize_memory_event_id("root", root_ctx)
    ts = int(datetime.now().timestamp())
    conn = sqlite3.connect(str(stores / "mem.db"))
    conn.execute(
        """INSERT INTO events (session_id, turn_number, type, content, extractions_json, created_at)
           VALUES (?, 10, 'ese_ledger', 'spawn', ?, ?)""",
        (
            root_eid,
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
    conn.execute(
        """INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at)
           VALUES (?, 0, ?, ?, ?)""",
        (
            root_eid,
            CHECKPOINT_SCHEMA_VERSION,
            json.dumps({"characters": root_ctx["characters"], "turn_count": 0}),
            ts,
        ),
    )
    conn.commit()
    conn.close()

    _persist_branch(stores, "root", None, 0, 30)
    _persist_branch(stores, "branch_b", "root", 30, 30)

    leaf_ctx = {
        "memory_session_id": "branch_b",
        "memory_mode": "event_sourced",
        "turn_count": 30,
        "characters": [{"name": "Hero", "character_id": "hero", "state": {"stats": {"hp": 100}}}],
        "scene": "test",
    }
    enable_event_sourced_mode(leaf_ctx)
    out = replay_session_to_context(leaf_ctx, 30, save_session_id="branch_b", persist=False)
    assert out["events_replayed"] >= 1
    hero = next(c for c in leaf_ctx["characters"] if c["name"] == "Hero")
    assert hero["state"]["stats"]["hp"] < 100
