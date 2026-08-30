#!/usr/bin/env python3
"""Direct SQLite stress against a temp DB (no LLM). Probes create/log/close leaks."""
from __future__ import annotations

import gc
import inspect
import shutil
import tempfile
import time
from pathlib import Path

import engine.memory_store as ms
from engine.memory_store import ensure_schema
from engine.sqlite_connect import connect_sqlite


def main() -> int:
    print("create_entity", inspect.signature(ms.create_entity))
    print("log_event", inspect.signature(ms.log_event))

    td = Path(tempfile.mkdtemp(prefix="et-dbstress-"))
    db = td / "stress.db"
    ms.DB_PATH = db
    ms._schema_ready = False
    ensure_schema()
    print("temp_db", db)

    t0 = time.time()
    world_id = "stress_world"
    # Prefer kwargs used by current API.
    try:
        wid = ms.create_entity(world_id, "world", world_id=world_id)
    except TypeError:
        wid = ms.create_entity(world_id, "world")
    print("world_entity", wid)

    n = 200
    for i in range(n):
        name = f"NPC_{i}"
        ms.create_entity(name, "character", world_id=world_id)
        ms.log_event(
            session_id=i % 5 + 1,
            turn_number=i + 1,
            event_type="dialogue",
            content=f"{name} whispered watchword stress-token-{i % 17} near Crossing Gate.",
            witnesses=[name],
        )

    elapsed = time.time() - t0
    con = connect_sqlite(db)
    try:
        entities = con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        events = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        print(f"created entities={entities} events={events} in {elapsed:.2f}s integrity={integrity}")
    finally:
        con.close()

    # Drop module connection caches if any, then delete DB files.
    gc.collect()
    ms._schema_ready = False
    for p in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm")):
        if p.exists():
            try:
                p.unlink()
            except OSError as ex:
                print("unlink_failed", p, ex)
                return 1
    shutil.rmtree(td, ignore_errors=True)
    print("temp_db_cleaned", not td.exists())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
