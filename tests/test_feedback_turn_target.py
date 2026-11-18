""" /good|/bad turn targeting against session_turns. """

from __future__ import annotations

import engine.session_store as ss
from engine.chat_commands import _ensure_feedback_snapshot, _record_style_feedback, _split_feedback_args


class _State:
    world_name = "test_world"


def _seed_turns(conn, sid: str, rows: list[tuple[int, str, str]]) -> None:
    parent = (
        "INSERT INTO save_sessions (session_id, world, context_json, turn_log_json, metadata_json, updated_at, created_at) "
        "VALUES (?, ?, '{}', '[]', '{}', 't', 't')"
    )
    stub = (
        "INSERT INTO sessions (session_id, world, context_json, turn_log_json, metadata_json, updated_at, created_at) "
        "VALUES (?, ?, '{}', '[]', '{}', 't', 't')"
    )
    conn.execute(parent, (sid, "w"))
    conn.execute(stub, (sid, "w"))
    for turn_no, user_input, narration in rows:
        conn.execute(
            "INSERT INTO session_turns (session_id, turn_no, user_input, narration_text, created_at) "
            "VALUES (?, ?, ?, ?, 't')",
            (sid, turn_no, user_input, narration),
        )
    conn.commit()


def test_get_session_turn_and_latest(tmp_path, monkeypatch):
    db = tmp_path / "engine.db"
    monkeypatch.setattr(ss, "DB_PATH", db)
    monkeypatch.setattr(ss, "_schema_ready", False)
    conn = ss._connect()
    try:
        ss._ensure_schema(conn)
        _seed_turns(conn, "s1", [(1, "hi", "Hello there."), (2, "yo", "Later beat.")])
    finally:
        conn.close()

    row = ss.get_session_turn("s1", 1)
    assert row["narration_text"] == "Hello there."
    latest = ss.latest_narrated_session_turn("s1")
    assert latest["turn_no"] == 2
    assert latest["narration_text"] == "Later beat."


def test_record_style_feedback_by_turn(tmp_path, monkeypatch):
    db = tmp_path / "engine.db"
    monkeypatch.setattr(ss, "DB_PATH", db)
    monkeypatch.setattr(ss, "_schema_ready", False)
    conn = ss._connect()
    try:
        ss._ensure_schema(conn)
        _seed_turns(conn, "s1", [(5, "act", "Rated prose.")])
    finally:
        conn.close()

    context = {
        "session_id": "s1",
        "world": "w",
        "session_prefs": {"style_steering_enabled": True, "style_steering_refresh_threshold": 99},
        "style_steering_cache": {},
    }
    events = []
    _record_style_feedback("/good", "5 crisp", context, _State(), events)
    rows = ss.list_narration_feedback("test_world", session_id="s1", sentiment="good", limit=5)
    assert rows, "expected a liked row"
    assert "Rated prose" in (rows[0].get("narration_excerpt") or "")
    assert events == [], "style feedback success is silent"

    _record_style_feedback("/good", "5 undo", context, _State(), events)
    assert ss.list_narration_feedback("test_world", session_id="s1", sentiment="good", limit=5) == []
    assert events == []


def test_ensure_feedback_snapshot_from_db(tmp_path, monkeypatch):
    db = tmp_path / "engine.db"
    monkeypatch.setattr(ss, "DB_PATH", db)
    monkeypatch.setattr(ss, "_schema_ready", False)
    conn = ss._connect()
    try:
        ss._ensure_schema(conn)
        _seed_turns(conn, "s1", [(3, "x", "Restored.")])
    finally:
        conn.close()

    context = {"session_id": "s1"}
    snap = _ensure_feedback_snapshot(context)
    assert snap["narration_text"] == "Restored."
    assert snap["turn_no"] == 3
    assert _split_feedback_args("@3")[2] == 3
