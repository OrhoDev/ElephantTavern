"""ESE persist is one SQLite transaction: rollback leaves no rows, publish waits on commit."""

from __future__ import annotations

import pytest

from engine.context import create_context
from engine.ese_apply import persist_applied_ese_ops
from engine.memory.schema import _connect
from engine.memory_store import create_entity, ensure_memory_event_id, ensure_schema, log_event
from engine.state_manager import StateManager


def _isolate_db(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _patch_deferred_analyst_pipeline(monkeypatch, fn_or_outcome):
    """Patch deferred worker analyst extract (pipeline + inline executor)."""
    if callable(fn_or_outcome):

        def _outcome(*args, **kwargs):
            return fn_or_outcome(*args, **kwargs)
    else:

        def _outcome(*args, **kwargs):
            return fn_or_outcome

    monkeypatch.setattr("engine.analyst.pipeline.execute_analyst_pipeline", _outcome)
    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _outcome)
    import engine.analyst as analyst_pkg

    analyst_pkg._CACHE.pop("execute_analyst_pipeline", None)

    class _ImmediateFuture:
        def __init__(self, value):
            self._value = value

        def result(self, timeout=None):
            return self._value

    class _ImmediatePool:
        def __init__(self, *args, **kwargs):
            pass

        def submit(self, fn, *args, **kwargs):
            return _ImmediateFuture(_outcome(*args, **kwargs))

        def shutdown(self, *args, **kwargs):
            pass

    monkeypatch.setattr("concurrent.futures.ThreadPoolExecutor", _ImmediatePool)


def _counts(session_id: int) -> dict:
    conn = _connect()
    try:
        events = conn.execute(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ?",
            (session_id,),
        ).fetchone()["n"]
        attrs = conn.execute(
            "SELECT COUNT(*) AS n FROM attributes WHERE session_id = ?",
            (session_id,),
        ).fetchone()["n"]
        rels = conn.execute(
            "SELECT COUNT(*) AS n FROM relations WHERE session_id = ?",
            (session_id,),
        ).fetchone()["n"]
        locations = conn.execute(
            "SELECT COUNT(*) AS n FROM entities WHERE type = 'location'",
        ).fetchone()["n"]
        return {"events": events, "attrs": attrs, "rels": rels, "locations": locations}
    finally:
        conn.close()


def _ctx(sm, chars, scene="Hall"):
    ctx = create_context(
        state_manager=sm,
        characters=chars,
        user_character="maki",
        scene=scene,
        mode="api",
    )
    ctx["turn_count"] = 4
    ctx["combat_active"] = True
    ctx["memory_session_id"] = "ese-txn-session"
    ctx["world"] = sm.world_name
    return ctx


def test_persist_rollback_leaves_zero_events_attrs_relations(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    sm = StateManager(world_name="standalone")
    maki = {
        "name": "Maki Zenin",
        "character_id": "maki",
        "state": {"stats": {"hp": 80, "max_hp": 100}},
    }
    ctx = _ctx(sm, [maki])
    sid = ensure_memory_event_id(ctx)
    create_entity("Maki Zenin", "character", world_id="standalone")
    before = _counts(sid)

    def _boom(*_a, **_k):
        raise RuntimeError("forced bulk failure")

    monkeypatch.setattr("engine.ese_apply.bulk_set_attributes", _boom)

    ese_out = {
        "applied_ops": [
            {
                "type": "milestone",
                "content": "The hall falls silent.",
                "committed": True,
            },
            {
                "type": "attribute",
                "attribute": "status.mood",
                "new_value": "tense",
                "_entity_id": create_entity("Maki Zenin", "character", world_id="standalone"),
                "committed": True,
                "confidence": 1.0,
            },
        ]
    }
    with pytest.raises(RuntimeError, match="forced bulk failure"):
        persist_applied_ese_ops(
            ese_out,
            ctx,
            session_id=sid,
            turn_number=4,
            push_character_vitals=True,
        )
    assert _counts(sid) == before


def test_spawn_vitals_and_ledger_land_in_one_commit(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    sm = StateManager(world_name="standalone")
    maki = {
        "name": "Maki Zenin",
        "character_id": "maki",
        "state": {"stats": {"hp": 80, "max_hp": 100, "ce": 10}},
    }
    ctx = _ctx(sm, [maki])
    sid = ensure_memory_event_id(ctx)
    create_entity("Maki Zenin", "character", world_id="standalone")

    ese_out = {
        "applied_ops": [
            {
                "type": "spawn_entity",
                "entity_id": "gojo",
                "spawned_name": "Maki Zenin",
                "committed": True,
            },
            {
                "type": "vitals_delta",
                "entity": "Maki Zenin",
                "committed": True,
            },
        ]
    }
    persist_applied_ese_ops(
        ese_out,
        ctx,
        session_id=sid,
        turn_number=4,
        push_character_vitals=True,
    )
    conn = _connect()
    try:
        types = {
            row["type"]
            for row in conn.execute(
                "SELECT type FROM events WHERE session_id = ?",
                (sid,),
            ).fetchall()
        }
        assert "spawn_entity" in types
        assert "ese_ledger" in types
        vitals = conn.execute(
            "SELECT COUNT(*) AS n FROM attributes WHERE session_id = ? AND key LIKE 'vitals.%'",
            (sid,),
        ).fetchone()["n"]
        assert vitals >= 1
    finally:
        conn.close()


def test_combat_location_mint_rolls_back_with_the_rest(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    sm = StateManager(world_name="standalone")
    maki = {
        "name": "Maki Zenin",
        "character_id": "maki",
        "state": {"stats": {"hp": 80, "max_hp": 100}},
    }
    ctx = _ctx(sm, [maki], scene="Unmapped Arena")
    sid = ensure_memory_event_id(ctx)
    create_entity("Maki Zenin", "character", world_id="standalone")
    before = _counts(sid)

    real_log = log_event

    def _log_then_fail(*args, **kwargs):
        if kwargs.get("event_type") == "ese_ledger":
            raise RuntimeError("ledger fail")
        return real_log(*args, **kwargs)

    monkeypatch.setattr("engine.ese_apply.log_event", _log_then_fail)

    ese_out = {
        "applied_ops": [
            {
                "type": "combat_state",
                "combat_active": True,
                "committed": True,
            }
        ]
    }
    with pytest.raises(RuntimeError, match="ledger fail"):
        persist_applied_ese_ops(
            ese_out,
            ctx,
            session_id=sid,
            turn_number=4,
            push_character_vitals=False,
        )
    after = _counts(sid)
    assert after["events"] == before["events"]
    assert after["attrs"] == before["attrs"]
    assert after["locations"] == before["locations"]


def test_deferred_persist_failure_leaves_live_roster_unchanged(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "sess-cp",
        "characters": [{"name": "A", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = []
    GAME_SESSION["analyst_generation"] = 0

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-1")

    def _boom(*_a, **_k):
        raise RuntimeError("persist exploded")

    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", _boom)
    _patch_deferred_analyst_pipeline(
        monkeypatch,
        lambda *a, **k: {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [{"type": "vitals_delta", "committed": True}],
            },
            "vitals_applied": {},
        },
    )
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _capturing_thread_class(threads))
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "A", "state": {"stats": {"hp": 10}}}]
    snap["scene"] = "Rooftop"
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "sess-cp"},
        context_snapshot=snap,
        turn_no=5,
    )
    threads[0]()

    assert live_ctx["characters"][0]["state"]["stats"]["hp"] == 100
    assert live_ctx["scene"] == "Hall"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_deferred_identity_fail_after_ese_persist_purges_and_skips_merge(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    import api.play_runtime as pr
    from api.state import GAME_SESSION
    from engine.memory_store import ensure_memory_event_id

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "ese-identity-fail",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
        "world": "standalone",
    }
    sid = ensure_memory_event_id(live_ctx)
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = [{"turn": 5, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 0

    merged = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: merged.append("checkpoint"))
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-1")
    monkeypatch.setattr(
        pr,
        "merge_character_roster_from_snapshot",
        lambda *a, **k: merged.append("merge") or False,
    )
    _patch_deferred_analyst_pipeline(
        monkeypatch,
        lambda *a, **k: {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "milestone",
                        "content": "The hall falls silent.",
                        "committed": True,
                    }
                ]
            },
            "vitals_applied": {},
        },
    )
    from engine.ese_apply import persist_applied_ese_ops as real_persist

    wrote = []

    def _persist_then_swap(*args, **kwargs):
        real_persist(*args, **kwargs)
        wrote.append(_counts(int(kwargs["session_id"])))
        GAME_SESSION["session_id"] = "save-other"

    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", _persist_then_swap)

    purged = []
    from engine.memory.replay import purge_session_memory_after_turn as real_purge

    def _purge(session_event_id, target_turn):
        purged.append((int(session_event_id), int(target_turn)))
        return real_purge(session_event_id, target_turn)

    monkeypatch.setattr("engine.memory.replay.purge_session_memory_after_turn", _purge)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _capturing_thread_class(threads))
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "ese-identity-fail"},
        context_snapshot=dict(live_ctx),
        turn_no=5,
    )
    threads[0]()

    assert wrote and wrote[0]["events"] >= 1
    assert purged == [(int(sid), 4)]
    assert _counts(sid)["events"] == 0
    assert "merge" not in merged
    diag = ((GAME_SESSION.get("turn_log") or [{}])[-1].get("diagnostics") or {})
    assert diag.get("deferred_state_merged") is not True

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def _capturing_thread_class(sink):
    """Drop-in for threading.Thread (deferred worker + ESE embed threads)."""

    class _CapturingThread:
        def __init__(self, target=None, args=(), kwargs=None, daemon=None, name=None):
            self._target = target
            sink.append(target)

        def start(self):
            return None

    return _CapturingThread
