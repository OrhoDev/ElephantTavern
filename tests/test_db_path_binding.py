"""Background writers stay on the DB they were scheduled against."""

import time
from pathlib import Path

import engine.memory_store as ms
import engine.session_store as ss
from engine.memory.schema import resolve_db_path, spawn_db_thread
from engine.sqlite_connect import connect_sqlite


def test_spawned_thread_keeps_the_path_from_schedule_time():
    scheduled = "file:et_bind_a?mode=memory&cache=shared"
    moved = "file:et_bind_b?mode=memory&cache=shared"
    ms.DB_PATH = scheduled
    seen = {}
    started = []

    def _worker():
        seen["during"] = str(resolve_db_path())
        started.append(True)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and "release" not in seen:
            time.sleep(0.01)
        seen["after"] = str(resolve_db_path())

    thread = spawn_db_thread(_worker, name="bind-test")
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not started:
        time.sleep(0.01)
    ms.DB_PATH = moved
    seen["release"] = True
    thread.join(2)
    assert seen["during"] == scheduled
    assert seen["after"] == scheduled
    assert str(resolve_db_path()) == moved


def test_scene_boot_does_not_write_the_host_db(tmp_path, monkeypatch):
    sim = Path(__file__).resolve().parents[1] / "scripts" / "llm_user_sim.py"
    if not sim.is_file():
        import pytest

        pytest.skip("local user sim is not in this checkout")
    host = Path(tmp_path) / "engine.db"
    ms.DB_PATH = host
    ss.DB_PATH = host
    ms._schema_ready = False
    ss._schema_ready = False
    ms.ensure_schema()
    conn = connect_sqlite(host)
    conn.execute("CREATE TABLE IF NOT EXISTS isolation_sentinel (id INTEGER)")
    conn.execute("INSERT INTO isolation_sentinel (id) VALUES (7)")
    conn.commit()
    conn.close()

    def _stamp():
        files = [host, Path(str(host) + "-wal"), Path(str(host) + "-shm")]
        return tuple(
            (p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None
            for p in files
        )

    before = _stamp()
    monkeypatch.setattr(
        "engine.rule_compiler.compile_rule_in_background",
        lambda *_a, **_k: None,
    )
    from scripts.llm_user_sim import _SCENES, _build_scene_ctx, _isolate_db

    pin = _isolate_db()
    try:
        ctx = _build_scene_ctx(_SCENES["gate"])
        assert ctx["scene"] == "Crossing Gate"
        assert str(ms.DB_PATH).startswith("file:et_user_sim_")
    finally:
        pin.close()
    assert _stamp() == before
    check = connect_sqlite(host)
    try:
        row = check.execute("SELECT id FROM isolation_sentinel").fetchone()
        assert int(row["id"]) == 7
    finally:
        check.close()
