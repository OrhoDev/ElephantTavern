"""ESE persist is one SQLite transaction: rollback leaves no rows, publish waits on commit."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.agenda_manager import (
    get_session_agendas,
    hydrate_session_agendas,
    seed_entity_agendas,
)
from engine.context import create_context
from engine.ese_apply import persist_applied_ese_ops
from engine.memory.schema import _connect
from engine.memory_store import (
    create_entity,
    ensure_memory_event_id,
    ensure_schema,
    log_event,
    resolve_entity_attributes_bulk,
)
from engine.state_manager import StateManager


def _isolate_db(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _patch_deferred_analyst_pipeline(monkeypatch, fn_or_outcome):
    """Patch deferred worker analyst extract (pipeline + inline executor)."""
    from tests.helpers.deferred_llm import patch_deferred_llm_stubs as _patch_deferred_llm_stubs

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
    _patch_deferred_llm_stubs(monkeypatch)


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
        user_character="guild_officer_kesh",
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
    guild_officer_kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 80, "max_hp": 100}},
    }
    ctx = _ctx(sm, [guild_officer_kesh])
    sid = ensure_memory_event_id(ctx)
    create_entity("Guild Officer Kesh", "character", world_id="standalone")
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
                "_entity_id": create_entity("Guild Officer Kesh", "character", world_id="standalone"),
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
    guild_officer_kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 80, "max_hp": 100, "ce": 10}},
    }
    ctx = _ctx(sm, [guild_officer_kesh])
    sid = ensure_memory_event_id(ctx)
    create_entity("Guild Officer Kesh", "character", world_id="standalone")

    ese_out = {
        "applied_ops": [
            {
                "type": "spawn_entity",
                "entity_id": "mira_ashford",
                "spawned_name": "Guild Officer Kesh",
                "committed": True,
            },
            {
                "type": "vitals_delta",
                "entity": "Guild Officer Kesh",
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
    guild_officer_kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 80, "max_hp": 100}},
    }
    ctx = _ctx(sm, [guild_officer_kesh], scene="Unmapped Arena")
    sid = ensure_memory_event_id(ctx)
    create_entity("Guild Officer Kesh", "character", world_id="standalone")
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
        "engine.roster_merge.merge_character_roster_from_snapshot",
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


def _fetchall(sql: str, params: tuple):
    conn = _connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _mood_op(entity_id: int, value: str) -> dict:
    return {
        "type": "attribute",
        "attribute": "status.mood",
        "new_value": value,
        "_entity_id": entity_id,
        "committed": True,
        "confidence": 1.0,
    }


def _relation_op(subject_id: int, object_id: int, predicate: str, strength: float, *, replace_pair: bool = False) -> dict:
    op = {
        "type": "relation",
        "_subject_id": subject_id,
        "_object_id": object_id,
        "predicate": predicate,
        "strength": strength,
        "valence": "positive",
        "memo": "",
        "committed": True,
    }
    if replace_pair:
        op["_replace_pair"] = True
    return op


def test_same_turn_persist_still_supersedes_attribute_relation_and_vitals(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    sm = StateManager(world_name="standalone")
    kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 40, "max_hp": 100}},
    }
    ctx = _ctx(sm, [kesh])
    ctx["turn_count"] = 6
    ctx["combat_active"] = True
    sid = ensure_memory_event_id(ctx)
    kesh_id = create_entity("Guild Officer Kesh", "character", world_id="standalone")
    other_id = create_entity("Sable", "character", world_id="standalone")
    persist_applied_ese_ops(
        {
            "applied_ops": [
                _mood_op(kesh_id, "calm"),
                _relation_op(kesh_id, other_id, "trusts", 0.4),
            ]
        },
        ctx,
        session_id=sid,
        turn_number=6,
        push_character_vitals=True,
    )
    kesh["state"]["stats"]["hp"] = 30
    ctx["combat_active"] = False
    persist_applied_ese_ops(
        {
            "applied_ops": [
                _mood_op(kesh_id, "wary"),
                _relation_op(kesh_id, other_id, "trusts", 0.8),
            ]
        },
        ctx,
        session_id=sid,
        turn_number=6,
        push_character_vitals=True,
    )
    mood = _fetchall(
        """
        SELECT value, superseded_by FROM attributes
        WHERE entity_id = ? AND key = 'status.mood' AND superseded_by IS NULL
        """,
        (kesh_id,),
    )
    assert len(mood) == 1
    assert mood[0]["value"] == "wary"
    hp = _fetchall(
        """
        SELECT value FROM attributes
        WHERE entity_id = ? AND key = 'vitals.hp' AND superseded_by IS NULL
        """,
        (kesh_id,),
    )
    assert hp[0]["value"] == "30"
    trusts = _fetchall(
        """
        SELECT strength FROM relations
        WHERE subject_id = ? AND object_id = ? AND predicate = 'trusts' AND superseded_by IS NULL
        """,
        (kesh_id, other_id),
    )
    assert float(trusts[0]["strength"]) == pytest.approx(0.8)
    combat = _fetchall(
        """
        SELECT value FROM attributes
        WHERE key = 'session.combat_active' AND session_id = ? AND superseded_by IS NULL
        """,
        (sid,),
    )
    assert combat[0]["value"] == "False"


def test_late_persist_does_not_supersede_newer_active_rows(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    sm = StateManager(world_name="standalone")
    kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 40, "max_hp": 100}},
    }
    ctx = _ctx(sm, [kesh])
    ctx["turn_count"] = 6
    ctx["combat_active"] = True
    sid = ensure_memory_event_id(ctx)
    kesh_id = create_entity("Guild Officer Kesh", "character", world_id="standalone")
    other_id = create_entity("Sable", "character", world_id="standalone")
    persist_applied_ese_ops(
        {
            "applied_ops": [
                _mood_op(kesh_id, "calm"),
                _relation_op(kesh_id, other_id, "trusts", 0.9),
            ]
        },
        ctx,
        session_id=sid,
        turn_number=6,
        push_character_vitals=True,
    )

    late = _ctx(sm, [{
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 11, "max_hp": 100}},
    }])
    late["turn_count"] = 5
    late["combat_active"] = False
    late["memory_session_id"] = ctx["memory_session_id"]
    persist_applied_ese_ops(
        {
            "applied_ops": [
                _mood_op(kesh_id, "angry"),
                _relation_op(kesh_id, other_id, "trusts", 0.2),
                _relation_op(kesh_id, other_id, "likes", 0.3, replace_pair=True),
            ]
        },
        late,
        session_id=sid,
        turn_number=5,
        push_character_vitals=True,
    )

    mood_now = _fetchall(
        """
        SELECT value, turn_number, superseded_by FROM attributes
        WHERE entity_id = ? AND key = 'status.mood' AND turn_number = 6
        """,
        (kesh_id,),
    )
    assert len(mood_now) == 1
    assert mood_now[0]["value"] == "calm"
    assert mood_now[0]["superseded_by"] is None
    mood_then = _fetchall(
        """
        SELECT value, superseded_by FROM attributes
        WHERE entity_id = ? AND key = 'status.mood' AND turn_number = 5
        """,
        (kesh_id,),
    )
    assert len(mood_then) == 1
    assert mood_then[0]["value"] == "angry"
    assert mood_then[0]["superseded_by"] is not None

    hp_now = _fetchall(
        """
        SELECT value, superseded_by FROM attributes
        WHERE entity_id = ? AND key = 'vitals.hp' AND turn_number = 6
        """,
        (kesh_id,),
    )
    assert len(hp_now) == 1
    assert hp_now[0]["value"] == "40"
    assert hp_now[0]["superseded_by"] is None
    hp_then = _fetchall(
        """
        SELECT value, superseded_by FROM attributes
        WHERE entity_id = ? AND key = 'vitals.hp' AND turn_number = 5
        """,
        (kesh_id,),
    )
    assert hp_then[0]["value"] == "11"
    assert hp_then[0]["superseded_by"] is not None

    trusts = _fetchall(
        """
        SELECT strength, source_turn, superseded_by FROM relations
        WHERE subject_id = ? AND object_id = ? AND predicate = 'trusts'
        ORDER BY source_turn
        """,
        (kesh_id, other_id),
    )
    by_turn = {int(row["source_turn"]): row for row in trusts}
    assert float(by_turn[6]["strength"]) == pytest.approx(0.9)
    assert by_turn[6]["superseded_by"] is None
    assert float(by_turn[5]["strength"]) == pytest.approx(0.2)
    assert by_turn[5]["superseded_by"] is not None
    likes = _fetchall(
        """
        SELECT superseded_by FROM relations
        WHERE subject_id = ? AND object_id = ? AND predicate = 'likes' AND superseded_by IS NULL
        """,
        (kesh_id, other_id),
    )
    assert len(likes) == 1

    combat = _fetchall(
        """
        SELECT value, turn_number, superseded_by FROM attributes
        WHERE key = 'session.combat_active' AND session_id = ?
        ORDER BY turn_number
        """,
        (sid,),
    )
    combat_by_turn = {int(row["turn_number"]): row for row in combat}
    assert combat_by_turn[6]["value"] == "True"
    assert combat_by_turn[6]["superseded_by"] is None
    assert combat_by_turn[5]["value"] == "False"
    assert combat_by_turn[5]["superseded_by"] is not None

    at_six = resolve_entity_attributes_bulk([kesh_id], session_event_id=sid, max_turn=6)[kesh_id]
    at_five = resolve_entity_attributes_bulk([kesh_id], session_event_id=sid, max_turn=5)[kesh_id]
    assert at_six["status.mood"] == "calm"
    assert at_six["vitals.hp"] == 40
    assert at_five["status.mood"] == "angry"
    assert at_five["vitals.hp"] == 11
    ledger = _fetchall(
        """
        SELECT COUNT(*) AS n FROM events
        WHERE session_id = ? AND turn_number = 5 AND type = 'ese_ledger'
        """,
        (sid,),
    )
    assert ledger[0]["n"] == 1


def _snapshot(session_id: int) -> dict:
    events = [
        (int(row["id"]), row["type"], row["content"], row["turn_number"])
        for row in _fetchall(
            "SELECT id, type, content, turn_number FROM events WHERE session_id = ? ORDER BY id",
            (session_id,),
        )
    ]
    attrs = [
        (int(row["id"]), row["key"], row["value"], row["turn_number"], row["superseded_by"])
        for row in _fetchall(
            """
            SELECT id, key, value, turn_number, superseded_by
            FROM attributes WHERE session_id = ? ORDER BY id
            """,
            (session_id,),
        )
    ]
    rels = [
        (
            int(row["id"]),
            row["predicate"],
            row["strength"],
            row["source_turn"],
            row["superseded_by"],
        )
        for row in _fetchall(
            """
            SELECT id, predicate, strength, source_turn, superseded_by
            FROM relations WHERE session_id = ? ORDER BY id
            """,
            (session_id,),
        )
    ]
    return {"events": events, "attrs": attrs, "rels": rels}


def test_retry_same_applied_ops_does_not_insert_again(tmp_path, monkeypatch):
    """A second persist of the same ops is a no-op. A different op on that turn still lands.

    Identity is the session, the turn, the op type, and the op's ids or canonical
    payload. The same milestone text on another turn is a different op. An unknown
    op type still writes nothing of its own.
    """
    _isolate_db(tmp_path, monkeypatch)
    sm = StateManager(world_name="standalone")
    kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 40, "max_hp": 100}},
    }
    ctx = _ctx(sm, [kesh])
    ctx["turn_count"] = 6
    ctx["combat_active"] = True
    sid = ensure_memory_event_id(ctx)
    kesh_id = create_entity("Guild Officer Kesh", "character", world_id="standalone")
    other_id = create_entity("Sable", "character", world_id="standalone")
    hall = "The hall falls silent."
    ops = [
        _mood_op(kesh_id, "calm"),
        _relation_op(kesh_id, other_id, "trusts", 0.4),
        {"type": "milestone", "content": hall, "committed": True},
        {"type": "milestone", "content": "Steel rings.", "committed": True},
        {
            "type": "combat_state",
            "combat_active": True,
            "evidence": "blades drawn",
            "committed": True,
        },
        {
            "type": "spawn_entity",
            "entity_id": "guild_officer_kesh",
            "spawned_name": "Guild Officer Kesh",
            "committed": True,
        },
        {"type": "not_a_real_op", "note": "ignored", "committed": True},
    ]
    ese_out = {"applied_ops": ops}
    persist_applied_ese_ops(
        ese_out,
        ctx,
        session_id=sid,
        turn_number=6,
        push_character_vitals=True,
    )
    stored = _snapshot(sid)
    assert any(row[1] == "milestone" and row[2] == hall for row in stored["events"])
    assert any(row[1] == "status.mood" and row[2] == "calm" for row in stored["attrs"])
    assert stored["rels"]
    assert not any(row[1] == "not_a_real_op" for row in stored["events"])
    assert sum(1 for row in stored["events"] if row[1] == "ese_ledger") == 1

    persist_applied_ese_ops(
        ese_out,
        ctx,
        session_id=sid,
        turn_number=6,
        push_character_vitals=True,
    )
    assert _snapshot(sid) == stored

    kesh["state"]["stats"]["hp"] = 22
    ctx["combat_active"] = False
    mixed = list(ops) + [
        _mood_op(kesh_id, "wary"),
        _relation_op(kesh_id, other_id, "trusts", 0.8),
        {"type": "milestone", "content": "A door opens.", "committed": True},
        {
            "type": "combat_state",
            "combat_active": False,
            "evidence": "sheathed",
            "committed": True,
        },
        {"type": "not_a_real_op", "note": "still ignored", "committed": True},
    ]
    persist_applied_ese_ops(
        {"applied_ops": mixed},
        ctx,
        session_id=sid,
        turn_number=6,
        push_character_vitals=True,
    )
    after_new = _snapshot(sid)
    assert sum(1 for row in after_new["events"] if row[2] == hall) == 1
    assert sum(1 for row in after_new["events"] if row[2] == "Steel rings.") == 1
    assert sum(1 for row in after_new["events"] if row[2] == "A door opens.") == 1
    assert sum(1 for row in after_new["events"] if row[1] == "spawn_entity") == 1
    assert sum(1 for row in after_new["events"] if "blades drawn" in (row[2] or "")) == 1
    assert sum(1 for row in after_new["events"] if "sheathed" in (row[2] or "")) == 1
    assert sum(1 for row in after_new["events"] if row[1] == "ese_ledger") == 2
    assert not any(row[1] == "not_a_real_op" for row in after_new["events"])
    moods = [row for row in after_new["attrs"] if row[1] == "status.mood"]
    assert len(moods) == 2
    assert [row[2] for row in moods if row[4] is None] == ["wary"]
    hp_rows = [row for row in after_new["attrs"] if row[1] == "vitals.hp"]
    assert len(hp_rows) == 2
    assert [row[2] for row in hp_rows if row[4] is None] == ["22"]
    assert sum(1 for row in after_new["attrs"] if row[1] == "vitals.max_hp") == 1
    trusts = [row for row in after_new["rels"] if row[1] == "trusts"]
    assert len(trusts) == 2
    assert float([row[2] for row in trusts if row[4] is None][0]) == pytest.approx(0.8)
    combat = [row for row in after_new["attrs"] if row[1] == "session.combat_active"]
    assert len(combat) == 2
    assert [row[2] for row in combat if row[4] is None] == ["False"]

    late = _ctx(sm, [{
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 11, "max_hp": 100}},
    }])
    late["turn_count"] = 5
    late["combat_active"] = True
    late["memory_session_id"] = ctx["memory_session_id"]
    late_ops = {
        "applied_ops": [
            _mood_op(kesh_id, "angry"),
            _relation_op(kesh_id, other_id, "trusts", 0.2),
            {"type": "milestone", "content": hall, "committed": True},
            {
                "type": "combat_state",
                "combat_active": True,
                "evidence": "blades drawn",
                "committed": True,
            },
            {"type": "not_a_real_op", "note": "ignored", "committed": True},
        ]
    }
    persist_applied_ese_ops(
        late_ops,
        late,
        session_id=sid,
        turn_number=5,
        push_character_vitals=True,
    )
    late_stored = _snapshot(sid)
    hall_rows = [row for row in late_stored["events"] if row[2] == hall]
    assert {row[3] for row in hall_rows} == {5, 6}
    angry = [row for row in late_stored["attrs"] if row[1] == "status.mood" and row[3] == 5]
    assert len(angry) == 1
    assert angry[0][2] == "angry"
    assert angry[0][4] is not None
    wary = [row for row in late_stored["attrs"] if row[1] == "status.mood" and row[3] == 6 and row[2] == "wary"]
    assert len(wary) == 1
    assert wary[0][4] is None
    hp_then = [row for row in late_stored["attrs"] if row[1] == "vitals.hp" and row[3] == 5]
    assert len(hp_then) == 1
    assert hp_then[0][2] == "11"
    assert hp_then[0][4] is not None
    hp_now = [row for row in late_stored["attrs"] if row[1] == "vitals.hp" and row[3] == 6 and row[4] is None]
    assert hp_now[0][2] == "22"
    combat_then = [
        row for row in late_stored["attrs"]
        if row[1] == "session.combat_active" and row[3] == 5
    ]
    assert len(combat_then) == 1
    assert combat_then[0][2] == "True"
    assert combat_then[0][4] is not None
    combat_now = [
        row for row in late_stored["attrs"]
        if row[1] == "session.combat_active" and row[4] is None
    ]
    assert combat_now[0][2] == "False"
    assert combat_now[0][3] == 6
    assert not any(row[1] == "not_a_real_op" for row in late_stored["events"])

    persist_applied_ese_ops(
        late_ops,
        late,
        session_id=sid,
        turn_number=5,
        push_character_vitals=True,
    )
    assert _snapshot(sid) == late_stored


def _capturing_thread_class(sink):
    """Drop-in for threading.Thread (deferred worker + ESE embed threads)."""

    class _CapturingThread:
        def __init__(self, target=None, args=(), kwargs=None, daemon=None, name=None):
            self._target = target
            sink.append(target)

        def start(self):
            return None

    return _CapturingThread


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)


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


def test_milestone_embed_starts_only_after_commit(mem, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "engine.memory.retrieval._embed_and_store_event",
        lambda *args, **_kwargs: calls.append(args),
    )
    sid_ctx = {"memory_session_id": "embed-ok", "world": "w"}

    sid = int(ensure_memory_event_id(sid_ctx))
    persist_applied_ese_ops(
        {"applied_ops": [{"type": "milestone", "content": "Hero swore an oath.", "committed": True}]},
        {"state_manager": SimpleNamespace(config={}), "world": "w"},
        session_id=sid,
        turn_number=2,
    )
    assert len(calls) == 1
    assert calls[0][1] == "Hero swore an oath."


def test_milestone_embed_skipped_when_transaction_rolls_back(mem, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "engine.memory.retrieval._embed_and_store_event",
        lambda *args, **_kwargs: calls.append(args),
    )
    real = log_event

    def _log(*args, **kwargs):
        if kwargs.get("event_type") == "ese_ledger":
            raise RuntimeError("fail after milestone")
        return real(*args, **kwargs)

    monkeypatch.setattr("engine.ese_apply.log_event", _log)
    sid_ctx = {"memory_session_id": "embed-rollback", "world": "w"}

    sid = int(ensure_memory_event_id(sid_ctx))
    with pytest.raises(RuntimeError):
        persist_applied_ese_ops(
            {"applied_ops": [{"type": "milestone", "content": "This must not embed.", "committed": True}]},
            {"state_manager": SimpleNamespace(config={}), "world": "w"},
            session_id=sid,
            turn_number=2,
        )
    assert calls == []
    conn = _connect()
    try:
        left = conn.execute(
            "SELECT id FROM events WHERE session_id = ? AND content = ?",
            (sid, "This must not embed."),
        ).fetchone()
    finally:
        conn.close()
    assert left is None


def test_replay_mode_does_not_duplicate_milestone_events(mem, monkeypatch):
    """Replaying the same milestone op does not insert a second event or search row.

    A normal persist still logs the event once. A later persist of that same op
    does not log it again. Replay still completes an agenda without writing that
    completion's milestone again.
    """
    monkeypatch.setattr("engine.memory.retrieval._embed_and_store_event", lambda *_a, **_k: None)

    sid = int(ensure_memory_event_id({"memory_session_id": "replay-milestone", "world": "rewind_world"}))
    ctx = {
        "world": "rewind_world",
        "memory_session_id": "replay-milestone",
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
        "characters": [],
    }
    ledger = {
        "applied_ops": [
            {"type": "milestone", "content": "The bell rang."},
            {"type": "spawn_entity", "spawned_name": "Scout", "entity_id": "scout"},
            {"type": "despawn_entity", "despawned_name": "Scout", "entity_id": "scout"},
        ]
    }
    persist_applied_ese_ops(ledger, ctx, session_id=sid, turn_number=3)
    persist_applied_ese_ops(ledger, ctx, session_id=sid, turn_number=3, replay_mode=True)

    def _typed(event_type, content=None):
        return [
            row
            for row in _session_events(sid)
            if row["type"] == event_type and (content is None or row["content"] == content)
        ]

    bell = _typed("milestone", "The bell rang.")
    assert len(bell) == 1
    assert len(_typed("spawn_entity")) == 1
    assert len(_typed("despawn_entity")) == 1
    conn = _connect()
    try:
        search_rows = conn.execute(
            "SELECT COUNT(*) AS n FROM events_fts WHERE rowid = ?",
            (int(bell[0]["id"]),),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert search_rows == 1

    persist_applied_ese_ops(ledger, ctx, session_id=sid, turn_number=3)
    assert len(_typed("milestone", "The bell rang.")) == 1
    assert len(_typed("spawn_entity")) == 1
    assert len(_typed("despawn_entity")) == 1

    eid = create_entity("Hero", "character", world_id="rewind_world")
    seed_entity_agendas(eid, [{"goal": "Ring the bell", "agenda_key": "ring_bell"}])
    hydrate_session_agendas(sid, "rewind_world")
    persist_applied_ese_ops(
        {
            "applied_ops": [
                {
                    "type": "complete_agenda",
                    "entity": "Hero",
                    "agenda_key": "ring_bell",
                    "_entity_id": eid,
                    "_milestone_content": "Hero rang the bell.",
                }
            ]
        },
        ctx,
        session_id=sid,
        turn_number=4,
        replay_mode=True,
    )
    statuses = {
        str(row.get("agenda_key")): row.get("status")
        for row in get_session_agendas(
            sid, "rewind_world", include_done=True, prompt_visible_only=False
        )
    }
    assert statuses.get("ring_bell") == "done"
    assert _typed("milestone", "Hero rang the bell.") == []
