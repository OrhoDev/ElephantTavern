"""SQLite lifecycle: one disk file at play, shared RAM in tests, FTS handles closed."""

from __future__ import annotations

import sqlite3

from engine.sqlite_connect import connect_sqlite, is_ephemeral_sqlite_target
from engine.state_manager import StateManager, close_state_manager


def test_ephemeral_target_detection():
    assert is_ephemeral_sqlite_target(":memory:")
    assert is_ephemeral_sqlite_target("file:et_test_abc?mode=memory&cache=shared")
    assert not is_ephemeral_sqlite_target("saves/engine.db")


def test_named_memory_uri_is_shared_across_connections():
    uri = f"file:et_lifecycle_share_{id(object())}?mode=memory&cache=shared"
    pin = connect_sqlite(uri)
    try:
        pin.execute("CREATE TABLE IF NOT EXISTS probe (id INTEGER PRIMARY KEY, v TEXT)")
        pin.execute("INSERT INTO probe (v) VALUES ('ok')")
        pin.commit()
        other = connect_sqlite(uri)
        try:
            row = other.execute("SELECT v FROM probe").fetchone()
            assert row["v"] == "ok"
        finally:
            other.close()
    finally:
        pin.close()


def test_autouse_fixture_shares_memory_and_session_stores():
    import engine.memory_store as ms
    import engine.session_store as ss

    assert is_ephemeral_sqlite_target(ms.DB_PATH)
    assert ms.DB_PATH == ss.DB_PATH
    conn = connect_sqlite(ms.DB_PATH)
    try:
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "entities" in tables
        assert "save_sessions" in tables
    finally:
        conn.close()


def test_state_manager_close_releases_fts_connection():
    sm = StateManager(world_name="standalone", enable_retriever=True)
    retriever = sm.retriever
    assert retriever is not None
    fts_conn = retriever.conn
    sm.close()
    assert sm.retriever is None
    try:
        fts_conn.execute("SELECT 1")
        closed = False
    except sqlite3.ProgrammingError:
        closed = True
    assert closed


def test_close_state_manager_ignores_mocks():
    close_state_manager(None)
    close_state_manager(object())


def test_deepcopy_context_reattaches_same_state_manager():
    from api.state import deepcopy_context

    sm = StateManager(world_name="standalone", enable_retriever=True)
    try:
        ctx = {"state_manager": sm, "turn_count": 3, "characters": [{"name": "A"}]}
        cloned = deepcopy_context(ctx)
        assert cloned["state_manager"] is sm
        assert cloned["turn_count"] == 3
        assert cloned["characters"] == [{"name": "A"}]
        assert cloned["characters"] is not ctx["characters"]
    finally:
        sm.close()


def test_set_game_session_context_closes_displaced_manager():
    from api.state import GAME_SESSION, set_game_session_context

    prev_ctx = GAME_SESSION.get("context")
    sm1 = StateManager(world_name="standalone", enable_retriever=True)
    sm2 = StateManager(world_name="standalone", enable_retriever=True)
    fts_conn = sm1.retriever.conn
    try:
        GAME_SESSION["context"] = {"state_manager": sm1}
        set_game_session_context({"state_manager": sm2, "turn_count": 1})
        assert GAME_SESSION["context"]["state_manager"] is sm2
        assert sm1.retriever is None
        try:
            fts_conn.execute("SELECT 1")
            closed = False
        except sqlite3.ProgrammingError:
            closed = True
        assert closed
    finally:
        sm2.close()
        if prev_ctx is not None:
            GAME_SESSION["context"] = prev_ctx
        else:
            GAME_SESSION.pop("context", None)


def test_reload_from_disk_keeps_identity_and_closes_old_fts():
    sm = StateManager(world_name="standalone", enable_retriever=True)
    try:
        old_retriever = sm.retriever
        old_conn = old_retriever.conn
        sm.reload_from_disk()
        assert sm.retriever is not None
        assert sm.retriever is not old_retriever
        try:
            old_conn.execute("SELECT 1")
            closed = False
        except sqlite3.ProgrammingError:
            closed = True
        assert closed
    finally:
        sm.close()


def test_merge_snapshot_reattaches_live_state_manager():
    from api.routers.session import merge_snapshot_into_context

    sm = StateManager(world_name="standalone", enable_retriever=True)
    try:
        live = {
            "state_manager": sm,
            "scene": "Now",
            "nce_active": [{"chunk_id": "new#9"}],
            "characters": [],
            "history": [],
        }
        snap = {
            "scene": "Then",
            "nce_active": [{"chunk_id": "oath#0"}],
            "characters": [],
            "turn_count": 2,
        }
        merged = merge_snapshot_into_context(live, snap, truncated=[])
        assert merged["state_manager"] is sm
        assert merged["nce_active"] == [{"chunk_id": "oath#0"}]
        assert merged["scene"] == "Then"
    finally:
        sm.close()


def test_merge_snapshot_without_snap_does_not_deepcopy_live_fts():
    from api.routers.session import merge_snapshot_into_context

    sm = StateManager(world_name="standalone", enable_retriever=True)
    try:
        live = {
            "state_manager": sm,
            "turn_count": 4,
            "characters": [{"name": "A"}],
            "history": [],
        }
        merged = merge_snapshot_into_context(live, None, truncated=[])
        assert merged["state_manager"] is sm
        assert merged["characters"] == [{"name": "A"}]
        assert merged["characters"] is not live["characters"]
    finally:
        sm.close()


def test_persist_compiled_index_writes_json_without_engine(tmp_path):
    import json

    from engine.nce.engine import NceEngine

    wdir = tmp_path / "zz_nce_persist_lifecycle"
    wdir.mkdir()
    (wdir / "world.json").write_text(
        json.dumps({"setting": "A quiet valley under ash."}),
        encoding="utf-8",
    )
    payload = NceEngine.persist_compiled_index(wdir)
    assert isinstance(payload, dict)
    index_path = wdir / "nce_index.json"
    assert index_path.is_file()
    data = json.loads(index_path.read_text(encoding="utf-8"))
    assert "entries" in data or "entries" in payload


def test_rehydrate_standalone_does_not_wipe_live_world_rules():
    from api.state import GAME_SESSION, _rehydrate_runtime_context

    sm = StateManager(world_name="standalone", enable_retriever=False)
    sm.world_rules = {"setting": "Keep me."}
    prev = GAME_SESSION.get("context")
    try:
        GAME_SESSION["context"] = {"state_manager": sm}
        out = _rehydrate_runtime_context({"standalone": True, "_rehydrate_world": "standalone"})
        assert out["state_manager"] is sm
        assert sm.world_rules.get("setting") == "Keep me."
    finally:
        sm.close()
        if prev is not None:
            GAME_SESSION["context"] = prev
        else:
            GAME_SESSION.pop("context", None)


def test_rehydrate_new_standalone_manager_clears_rules():
    from api.state import GAME_SESSION, _rehydrate_runtime_context
    from engine.state_manager import close_state_manager

    prev = GAME_SESSION.get("context")
    GAME_SESSION.pop("context", None)
    out = None
    try:
        out = _rehydrate_runtime_context({"standalone": True, "_rehydrate_world": "standalone"})
        sm = out["state_manager"]
        assert sm is not None
        assert sm.world_rules == {}
    finally:
        if out and out.get("state_manager") is not None:
            close_state_manager(out["state_manager"])
        if prev is not None:
            GAME_SESSION["context"] = prev
        else:
            GAME_SESSION.pop("context", None)



