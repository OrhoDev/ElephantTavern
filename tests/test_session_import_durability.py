"""Import commits the save document and the memory graph together."""

from __future__ import annotations

import pytest

from engine.context.session_persist import import_session, load_session
from engine.memory.policy import enable_event_sourced_mode
from engine.memory.schema import _connect
from engine.memory_store import (
    create_entity,
    log_event,
    normalize_memory_event_id,
    set_relation,
)
from engine.session_store import persist_session
from engine.sqlite_connect import connect_sqlite
import engine.memory.transfer as transfer
import engine.memory_store as memory_store
import engine.session_store as session_store


def _counts():
    mem = _connect()
    try:
        events = [
            (int(row["session_id"]), str(row["content"] or ""))
            for row in mem.execute(
                "SELECT session_id, content FROM events ORDER BY id"
            ).fetchall()
        ]
        moods = int(
            mem.execute("SELECT COUNT(*) FROM attributes WHERE key = 'mood'").fetchone()[0]
        )
    finally:
        mem.close()
    saves = session_store._connect()
    try:
        docs = [
            str(row["session_id"])
            for row in saves.execute(
                "SELECT session_id FROM save_sessions ORDER BY session_id"
            ).fetchall()
        ]
        turns = [
            (str(row["session_id"]), int(row["turn_no"]), str(row["user_input"] or ""))
            for row in saves.execute(
                "SELECT session_id, turn_no, user_input FROM session_turns ORDER BY session_id, turn_no"
            ).fetchall()
        ]
    finally:
        saves.close()
    return events, moods, docs, turns


def _prior_save() -> str:
    save_id = "durable-before"
    ctx = {
        "memory_session_id": save_id,
        "world": "scenario_world",
        "scene": "Kitchen",
        "turn_count": 2,
        "user_character_label": "Jordan Reed",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan"},
            {"name": "Ren Carver", "character_id": "ren"},
        ],
    }
    enable_event_sourced_mode(ctx)
    sid = normalize_memory_event_id(save_id, ctx)
    ren = create_entity("Ren Carver", "character", world_id="scenario_world")
    jordan = create_entity("Jordan Reed", "character", world_id="scenario_world")
    set_relation(ren, "tolerates", jordan, memo="kept", session_id=sid)
    log_event(sid, 2, "turn", "Ren kept the old cup.", witnesses=["Ren Carver"])
    persist_session(
        {
            "metadata": {
                "session_id": save_id,
                "world": "scenario_world",
                "label": "before",
            },
            "context": ctx,
            "turn_log": [
                {
                    "turn": 2,
                    "user_input": "old",
                    "panels": [{"type": "narration", "text": "old scene"}],
                }
            ],
        }
    )
    return save_id


def _incoming(session_id: str = "ignored") -> dict:
    return {
        "metadata": {
            "session_id": session_id,
            "world": "scenario_world",
            "label": "after",
        },
        "context": {"world": "scenario_world", "scene": "Alley"},
        "turn_log": [
            {
                "turn": 1,
                "user_input": "new",
                "panels": [{"type": "narration", "text": "new scene"}],
            }
        ],
        "memory_graph": {
            "version": 1,
            "events": [
                {"turn_number": 1, "type": "turn", "content": "first imported beat"},
                {
                    "turn_number": 2,
                    "type": "milestone",
                    "content": "second imported beat",
                    "is_milestone": True,
                },
            ],
            "attributes": [
                {
                    "key": "mood",
                    "value": "angry",
                    "value_type": "text",
                    "entity": {
                        "name": "Ren Carver",
                        "type": "character",
                        "world_id": "scenario_world",
                    },
                }
            ],
            "relations": [
                {
                    "predicate": "trusts",
                    "memo": "should not stick",
                    "subject": {
                        "name": "Ren Carver",
                        "type": "character",
                        "world_id": "scenario_world",
                    },
                    "object": {
                        "name": "Jordan Reed",
                        "type": "character",
                        "world_id": "scenario_world",
                    },
                }
            ],
            "checkpoints": [{"turn_number": 1, "state": {"scene": "Alley"}}],
        },
    }


def _fail_on_attribute(monkeypatch) -> dict:
    seen = {"events": 0, "attrs": 0}
    real_event = transfer._insert_imported_event

    def counting_event(session_id, row, conn):
        seen["events"] += 1
        return real_event(session_id, row, conn)

    def boom(session_id, row, fallback_world, conn):
        seen["attrs"] += 1
        raise RuntimeError("graph failed mid-way")

    monkeypatch.setattr(transfer, "_insert_imported_event", counting_event)
    monkeypatch.setattr(transfer, "_apply_attribute", boom)
    return seen


def test_failed_graph_import_drops_document_and_partial_rows(monkeypatch):
    save_id = _prior_save()
    before = _counts()
    seen = _fail_on_attribute(monkeypatch)

    with pytest.raises(RuntimeError, match="graph failed mid-way"):
        import_session(_incoming())

    assert seen["events"] >= 2
    assert seen["attrs"] == 1
    assert _counts() == before
    loaded = load_session(save_id)
    assert loaded["metadata"]["label"] == "before"
    assert loaded["context"]["scene"] == "Kitchen"
    events, moods, docs, turns = _counts()
    assert docs == [save_id]
    assert moods == 0
    assert turns == [(save_id, 2, "old")]
    assert all(content != "first imported beat" for _sid, content in events)


def test_failed_overwrite_keeps_previous_save_and_rows(monkeypatch):
    save_id = _prior_save()
    before_events = _counts()[0]
    calls = {"n": 0}
    real_event = transfer._insert_imported_event

    def flaky(session_id, row, conn):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise RuntimeError("graph failed mid-way")
        return real_event(session_id, row, conn)

    monkeypatch.setattr(transfer, "_insert_imported_event", flaky)

    with pytest.raises(RuntimeError, match="graph failed mid-way"):
        import_session(_incoming(save_id), overwrite=True)

    assert calls["n"] >= 2
    events, moods, docs, turns = _counts()
    assert events == before_events
    assert moods == 0
    assert docs == [save_id]
    assert turns == [(save_id, 2, "old")]
    loaded = load_session(save_id)
    assert loaded["metadata"]["label"] == "before"
    assert loaded["context"]["scene"] == "Kitchen"
    assert "first imported beat" not in " ".join(content for _sid, content in events)


def _use_split_stores(tmp_path, monkeypatch):
    mem_path = tmp_path / "mem.db"
    sess_path = tmp_path / "sess.db"
    monkeypatch.setattr(memory_store, "DB_PATH", mem_path)
    monkeypatch.setattr(memory_store, "_schema_ready", False)
    monkeypatch.setattr(session_store, "DB_PATH", sess_path)
    monkeypatch.setattr(session_store, "_schema_ready", False)
    return mem_path, sess_path


def test_split_stores_commit_document_and_graph_together(tmp_path, monkeypatch):
    mem_path, sess_path = _use_split_stores(tmp_path, monkeypatch)
    result = import_session(_incoming("split-ok"))
    sid = result["session_id"]
    assert result["memory_imported"] is True
    loaded = load_session(sid)
    assert loaded["metadata"]["label"] == "after"
    assert loaded["context"]["scene"] == "Alley"
    mem = connect_sqlite(mem_path)
    sess = connect_sqlite(sess_path)
    try:
        contents = [
            str(row["content"] or "")
            for row in mem.execute("SELECT content FROM events ORDER BY id").fetchall()
        ]
        moods = int(
            mem.execute("SELECT COUNT(*) FROM attributes WHERE key = 'mood'").fetchone()[0]
        )
        doc_count = int(
            sess.execute(
                "SELECT COUNT(*) FROM save_sessions WHERE session_id = ?",
                (sid,),
            ).fetchone()[0]
        )
        turn_count = int(
            sess.execute(
                "SELECT COUNT(*) FROM session_turns WHERE session_id = ?",
                (sid,),
            ).fetchone()[0]
        )
        mem_docs = int(mem.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'save_sessions'"
        ).fetchone()[0])
    finally:
        mem.close()
        sess.close()
    assert contents == ["first imported beat", "second imported beat"]
    assert moods == 1
    assert doc_count == 1
    assert turn_count == 1
    assert mem_docs == 0


def test_split_stores_roll_back_partial_graph_and_document(tmp_path, monkeypatch):
    mem_path, sess_path = _use_split_stores(tmp_path, monkeypatch)
    seen = _fail_on_attribute(monkeypatch)

    with pytest.raises(RuntimeError, match="graph failed mid-way"):
        import_session(_incoming("split-save"))

    assert seen["events"] >= 2
    assert seen["attrs"] == 1
    mem = connect_sqlite(mem_path)
    sess = connect_sqlite(sess_path)
    try:
        event_count = int(mem.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        mood_count = int(
            mem.execute("SELECT COUNT(*) FROM attributes WHERE key = 'mood'").fetchone()[0]
        )
        doc_count = int(sess.execute("SELECT COUNT(*) FROM save_sessions").fetchone()[0])
        turn_count = int(sess.execute("SELECT COUNT(*) FROM session_turns").fetchone()[0])
    finally:
        mem.close()
        sess.close()
    assert event_count == 0
    assert mood_count == 0
    assert doc_count == 0
    assert turn_count == 0
