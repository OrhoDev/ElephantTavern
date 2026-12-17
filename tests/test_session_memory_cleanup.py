"""Agenda completion inside one write txn, session memory delete/branch cleanup, atomic turn replace."""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from engine.agenda_manager import (
    complete_session_agenda,
    get_session_agendas,
    seed_entity_agendas,
)
from engine.ese_apply import apply_ese_ops, persist_applied_ese_ops
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import (
    _connect,
    clone_session_memory_upto,
    create_entity,
    delete_session_memory,
    ensure_schema,
    log_event,
    memory_transaction,
    normalize_memory_event_id,
    replace_turn_episodic_event,
)


@pytest.fixture()
def file_db(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    ensure_schema()
    return tmp_path / "engine.db"


def _agenda_status(sid: int, world: str) -> dict:
    return {r["agenda_key"]: r["status"] for r in get_session_agendas(sid, world, include_done=True)}


def test_complete_agenda_inside_memory_transaction_hydrates_on_same_conn(file_db):
    eid = create_entity("Hero", "character", world_id="txn_world")
    seed_entity_agendas(eid, [{"goal": "Win the duel", "priority": 5, "agenda_key": "win_duel"}])
    context = {
        "world": "txn_world",
        "memory_session_id": "txn-agenda-1",
        "turn_count": 3,
        "characters": [{"name": "Hero"}],
        "combat_active": False,
    }
    sid = int(ensure_memory_event_id(context))
    change = {
        "type": "complete_agenda",
        "entity": "Hero",
        "agenda_key": "win_duel",
        "confidence": 0.9,
        "committed": True,
        "_entity_id": eid,
    }
    ese_out = apply_ese_ops([change], context, session_id=sid, turn_number=3, persist_changes=False)
    assert ese_out["applied_ops"]

    conn = _connect()
    try:
        conn.execute("DELETE FROM agenda_session_state WHERE session_id = ?", (sid,))
        conn.commit()
    finally:
        conn.close()

    with memory_transaction() as txn:
        log_event(sid, 3, "action", "unrelated analyst write", conn=txn)
        persist_applied_ese_ops(ese_out, context, session_id=sid, turn_number=3, conn=txn)
        again = complete_session_agenda(sid, eid, "win_duel", 3, world_id="txn_world", conn=txn)
        assert again is None

    assert _agenda_status(sid, "txn_world") == {"win_duel": "done"}
    conn = _connect()
    try:
        milestone = conn.execute(
            "SELECT content FROM events WHERE session_id = ? AND type = 'milestone'",
            (sid,),
        ).fetchall()
        other = conn.execute(
            "SELECT 1 FROM events WHERE session_id = ? AND content = 'unrelated analyst write'",
            (sid,),
        ).fetchone()
    finally:
        conn.close()
    assert len(milestone) == 1 and "Win the duel" in milestone[0]["content"]
    assert other is not None


def _seed_session_rows(sid: int, agenda_id: int) -> None:
    ts = int(datetime.now().timestamp())
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO agenda_session_state (session_id, agenda_id, status, resolved_turn, resolved_at) "
            "VALUES (?, ?, 'done', 2, ?)",
            (sid, agenda_id, ts),
        )
        conn.commit()
    finally:
        conn.close()


def _agenda_id(eid: int) -> int:
    conn = _connect()
    try:
        return int(conn.execute("SELECT id FROM agendas WHERE entity_id = ?", (eid,)).fetchone()["id"])
    finally:
        conn.close()


def test_delete_session_memory_clears_agenda_state(file_db):
    eid = create_entity("Hero", "character", world_id="del_world")
    seed_entity_agendas(eid, [{"goal": "Win", "agenda_key": "win"}])
    sid = normalize_memory_event_id("del-mem")
    keep = normalize_memory_event_id("keep-mem")
    _seed_session_rows(sid, _agenda_id(eid))
    _seed_session_rows(keep, _agenda_id(eid))
    log_event(sid, 1, "turn", "hero speaks")

    delete_session_memory("del-mem")

    conn = _connect()
    try:
        for table in ("agenda_session_state", "events"):
            n = conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE session_id = ?", (sid,)).fetchone()["n"]
            assert n == 0, table
        assert conn.execute("SELECT COUNT(*) AS n FROM events_fts").fetchone()["n"] == 0
        kept = conn.execute(
            "SELECT COUNT(*) AS n FROM agenda_session_state WHERE session_id = ?", (keep,)
        ).fetchone()["n"]
    finally:
        conn.close()
    assert kept == 1


def test_delete_session_memory_clears_archive_rows(file_db):
    sid = normalize_memory_event_id("del-arch")
    keep = normalize_memory_event_id("keep-arch")
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO analyst_archive_items
                (session_id, source_turn, ordinal, payload_json, created_at)
            VALUES (?, 2, 0, '{}', 1)
            """,
            (sid,),
        )
        conn.execute(
            """
            INSERT INTO analyst_archive_items
                (session_id, source_turn, ordinal, payload_json, created_at)
            VALUES (?, 2, 0, '{}', 1)
            """,
            (keep,),
        )
        conn.execute(
            """
            INSERT INTO analyst_archive_decisions
                (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
            VALUES (?, ?, 2, 0, 'kept', 3)
            """,
            (sid, sid),
        )
        conn.execute(
            """
            INSERT INTO analyst_archive_decisions
                (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
            VALUES (?, ?, 2, 0, 'kept', 3)
            """,
            (keep, keep),
        )
        conn.execute(
            """
            INSERT INTO analyst_archive_decisions
                (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
            VALUES (?, ?, 2, 1, 'dismissed', 4)
            """,
            (keep, sid),
        )
        conn.commit()
    finally:
        conn.close()

    delete_session_memory("del-arch")

    conn = _connect()
    try:
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM analyst_archive_items WHERE session_id = ?",
            (sid,),
        ).fetchone()["n"] == 0
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM analyst_archive_items WHERE session_id = ?",
            (keep,),
        ).fetchone()["n"] == 1
        assert conn.execute(
            """
            SELECT COUNT(*) AS n FROM analyst_archive_decisions
            WHERE decided_on_session = ? OR source_session_id = ?
            """,
            (sid, sid),
        ).fetchone()["n"] == 0
        assert conn.execute(
            """
            SELECT COUNT(*) AS n FROM analyst_archive_decisions
            WHERE decided_on_session = ? AND source_session_id = ?
            """,
            (keep, keep),
        ).fetchone()["n"] == 1
    finally:
        conn.close()


def test_clone_copies_agenda_state_respecting_fork_turn(file_db):
    eid = create_entity("Hero", "character", world_id="clone_world")
    seed_entity_agendas(
        eid,
        [{"goal": "Train", "agenda_key": "train"}, {"goal": "Win", "agenda_key": "win"}],
    )
    src = normalize_memory_event_id("clone-parent")
    dst = normalize_memory_event_id("clone-branch")
    conn = _connect()
    try:
        ids = {
            r["agenda_key"]: int(r["id"])
            for r in conn.execute("SELECT id, agenda_key FROM agendas WHERE entity_id = ?", (eid,))
        }
        conn.execute(
            "INSERT INTO agenda_session_state (session_id, agenda_id, status, resolved_turn, resolved_at) "
            "VALUES (?, ?, 'done', 2, 1), (?, ?, 'done', 5, 1)",
            (src, ids["train"], src, ids["win"]),
        )
        conn.commit()
    finally:
        conn.close()

    clone_session_memory_upto("clone-parent", "clone-branch", 3)

    assert _agenda_status(dst, "clone_world") == {"train": "done", "win": "active"}
    assert _agenda_status(src, "clone_world") == {"train": "done", "win": "done"}


def test_replace_turn_episodic_event_is_atomic(file_db, monkeypatch):
    sid = normalize_memory_event_id("replace-mem")
    first = replace_turn_episodic_event(sid, 4, "original turn text", witnesses=["Hero"])
    assert first

    def _boom(*_a, **_k):
        raise RuntimeError("insert failed")

    monkeypatch.setattr("engine.memory.events.log_event", _boom)
    with pytest.raises(RuntimeError):
        replace_turn_episodic_event(sid, 4, "replacement text", witnesses=["Hero"])

    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT id, content FROM events WHERE session_id = ? AND type = 'turn'", (sid,)
        ).fetchall()
        fts = conn.execute(
            "SELECT rowid FROM events_fts WHERE events_fts MATCH 'original'"
        ).fetchall()
    finally:
        conn.close()
    assert [(r["id"], r["content"]) for r in rows] == [(first, "original turn text")]
    assert [r["rowid"] for r in fts] == [first]


def _save(session_id: str, context: dict) -> None:
    from engine.session_store import persist_session

    persist_session(
        {
            "metadata": {"session_id": session_id, "world": "del_world"},
            "context": context,
            "turn_log": [],
        }
    )


def _event_count(sid: int) -> int:
    conn = _connect()
    try:
        return int(conn.execute("SELECT COUNT(*) AS n FROM events WHERE session_id = ?", (sid,)).fetchone()["n"])
    finally:
        conn.close()


def test_delete_session_uses_context_memory_identity(file_db):
    from engine.session_store import delete_session, load_session

    _save("save_a", {"memory_session_id": "mem-uuid-a"})
    mem = normalize_memory_event_id("mem-uuid-a")
    log_event(mem, 1, "turn", "a turn")

    assert delete_session("save_a") is True
    assert load_session("save_a") is None
    assert _event_count(mem) == 0


def test_delete_session_keeps_memory_shared_with_another_save(file_db):
    from engine.session_store import delete_session, load_session

    _save("parent_save", {"memory_session_id": "parent-mem"})
    shared = normalize_memory_event_id("parent-mem")
    _save("legacy_branch", {"memory_session_id": "legacy_branch", "memory_event_id": shared})
    log_event(shared, 1, "turn", "parent turn")

    assert delete_session("legacy_branch") is True
    assert load_session("legacy_branch") is None
    assert _event_count(shared) == 1


def test_delete_session_memory_failure_keeps_save(file_db, monkeypatch):
    from engine.session_store import delete_session, load_session

    _save("save_b", {"memory_session_id": "mem-uuid-b"})

    def _boom(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("engine.memory_store.delete_session_memory", _boom)
    with pytest.raises(sqlite3.OperationalError):
        delete_session("save_b")
    assert load_session("save_b") is not None


def test_delete_session_keeps_sandbox_shared_with_another_save(file_db, tmp_path, monkeypatch):
    from engine.session_store import delete_session, load_session, persist_session

    worlds = tmp_path / "worlds"
    worlds.mkdir()
    monkeypatch.setattr("engine.dm_sandbox.WORLDS_DIR", worlds)
    sandbox = "dm_shareguard"
    root = worlds / sandbox
    root.mkdir()
    (root / "world.json").write_text("{}", encoding="utf-8")

    def _save(session_id: str, memory_id: str) -> None:
        persist_session(
            {
                "metadata": {
                    "session_id": session_id,
                    "world": sandbox,
                    "sandbox_world_id": sandbox,
                },
                "context": {
                    "sandbox_world_id": sandbox,
                    "memory_session_id": memory_id,
                    "chat_mode": "character_dm",
                },
                "turn_log": [],
            }
        )

    _save("save_parent", "mem-parent")
    _save("save_branch", "mem-branch")

    assert delete_session("save_branch") is True
    assert root.is_dir()
    assert (root / "world.json").is_file()
    kept = load_session("save_parent")
    assert kept is not None
    meta = kept.get("metadata") or {}
    ctx = kept.get("context") or {}
    assert str(meta.get("sandbox_world_id") or "").lower() == sandbox
    assert str(ctx.get("sandbox_world_id") or "").lower() == sandbox

    assert delete_session("save_parent") is True
    assert not root.exists()


def _session_events(session_id):
    conn = _connect()
    try:
        return [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, turn_number, type, content
                FROM events WHERE session_id = ? ORDER BY id
                """,
                (int(session_id),),
            ).fetchall()
        ]
    finally:
        conn.close()


def test_failed_anchor_replace_keeps_previous_rows(file_db, monkeypatch):
    """The replacement write and the anchor delete commit together.

    When the write fails after the delete has run, the transaction rolls back
    and the previous anchor rows are still there.
    """
    from types import SimpleNamespace

    from api.play_runtime import replace_turn_analyst_ledger

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "anchor-replace",
        "turn_count": 4,
        "characters": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    monkeypatch.setattr("engine.memory.retrieval._embed_and_store_event", lambda *_a, **_k: None)
    assert replace_turn_analyst_ledger(
        live_ctx=ctx,
        ese_ledger={"applied_ops": [{"type": "milestone", "content": "kept oath"}]},
        turn_no=4,
    ) is True
    before = [(row["id"], row["type"], row["content"]) for row in _session_events(sid)]
    assert any(content == "kept oath" for _event_id, _event_type, content in before)

    real = log_event

    def _log(*args, **kwargs):
        if kwargs.get("event_type") == "ese_ledger":
            raise RuntimeError("ledger write failed")
        return real(*args, **kwargs)

    monkeypatch.setattr("engine.ese_apply.log_event", _log)
    assert replace_turn_analyst_ledger(
        live_ctx=ctx,
        ese_ledger={"applied_ops": [{"type": "milestone", "content": "lost oath"}]},
        turn_no=4,
    ) is False
    after = [(row["id"], row["type"], row["content"]) for row in _session_events(sid)]
    assert after == before
    assert not any(content == "lost oath" for _event_id, _event_type, content in after)
