"""Same-turn regen drafts must replace analyst SQLite state, not stack it."""

from __future__ import annotations

import copy

import pytest

from engine.memory_store import ensure_schema
from engine.memory.schema import _connect

from tests.helpers.deferred_llm import patch_deferred_llm_stubs as _patch_deferred_llm_stubs


class _CapturingThread:
    """Stand in for ``threading.Thread`` as either a factory instance or a class."""

    def __init__(self, bucket=None, *args, **kwargs):
        if isinstance(bucket, list):
            self._bucket = bucket
            self._target = None
            return
        self._bucket = None
        self._target = kwargs.get("target") or (bucket if callable(bucket) else None)

    def __call__(self, target=None, daemon=None, **_kwargs):
        if self._bucket is not None:
            self._bucket.append(target)
        return type("_Handle", (), {"start": lambda _self: None})()

    def start(self):
        return None


@pytest.fixture()
def isolated_mem(tmp_path, monkeypatch):
    db_path = tmp_path / "engine.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return db_path


class _FakeSM:
    world_name = "test"
    config = {}


def _live_ctx(turn: int = 3):
    return {
        "turn_count": turn,
        "memory_session_id": "regen-iso",
        "memory_mode": "event_sourced",
        "world": "test",
        "world_id": "test",
        "characters": [
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "state": {"stats": {"hp": 100, "max_hp": 100}},
            }
        ],
        "scene": "Practice room",
        "combat_active": False,
        "chrono": {},
        "global_inventory": [],
        "world_state": "",
        "nce_muted_entries": {},
        "event_log": [],
        "user_character": "Jordan Reed",
        "_regen_nonce": "nonce-a",
    }


def test_regen_draft_b_replaces_draft_a_mood_and_milestones(isolated_mem, monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, bump_analyst_generation
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import create_entity, ensure_memory_event_id

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()

    live = _live_ctx(3)
    enable_event_sourced_mode(live)
    sid = ensure_memory_event_id(live)
    create_entity("Ren Carver", "character", world_id="test")

    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-regen"
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION["turn_log"] = [
        {
            "turn": 3,
            "active_draft_index": 0,
            "drafts": [
                {"panels": [], "diagnostics": {}},
                {"panels": [], "diagnostics": {}},
            ],
            "_runtime": {
                "turn": 3,
                "user_input": "Where is Mira?",
                "pre_context": copy.deepcopy(live),
                "draft_contexts": [copy.deepcopy(live), copy.deepcopy(live)],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]

    from engine.memory_store import get_entity_id_by_name

    ren_eid = get_entity_id_by_name("Ren Carver", world_id="test")

    def _analyst_a(*_a, **_k):
        return {
            "status": "success",
            "extractions": [
                {
                    "type": "attribute",
                    "entity": "Ren Carver",
                    "attribute": "status.mood",
                    "new_value": "annoyed",
                    "committed": True,
                    "confidence": 0.9,
                },
                {
                    "type": "milestone",
                    "content": "Draft A only milestone",
                    "committed": True,
                },
            ],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "entity": "Ren Carver",
                        "attribute": "status.mood",
                        "new_value": "annoyed",
                        "committed": True,
                        "_entity_id": ren_eid,
                    },
                    {
                        "type": "milestone",
                        "content": "Draft A only milestone",
                        "committed": True,
                    },
                ],
                "vitals_applied": {},
            },
        }

    def _analyst_b(*_a, **_k):
        return {
            "status": "success",
            "extractions": [
                {
                    "type": "attribute",
                    "entity": "Ren Carver",
                    "attribute": "status.mood",
                    "new_value": "happy",
                    "committed": True,
                    "confidence": 0.9,
                },
            ],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "entity": "Ren Carver",
                        "attribute": "status.mood",
                        "new_value": "happy",
                        "committed": True,
                        "_entity_id": ren_eid,
                    },
                ],
                "vitals_applied": {},
            },
        }

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-regen")
    monkeypatch.setattr(
        "engine.roster_merge.merge_character_roster_from_snapshot",
        lambda *a, **k: True,
    )
    threads = []
    _patch_deferred_llm_stubs(monkeypatch)
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _analyst_a)

    snap_a = copy.deepcopy(live)
    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "draft a",
            "memory_session_id": "regen-iso",
            "active_draft_index": 0,
        },
        context_snapshot=snap_a,
        turn_no=3,
    )
    threads[0]()

    conn = _connect()
    try:
        mood = conn.execute(
            """
            SELECT value FROM attributes
            WHERE session_id = ? AND key = 'status.mood' AND superseded_by IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        assert mood is not None and mood["value"] == "annoyed"
        milestones = conn.execute(
            """
            SELECT content FROM events
            WHERE session_id = ? AND turn_number = 3 AND type = 'milestone'
            """,
            (sid,),
        ).fetchall()
        assert any("Draft A only" in str(r["content"]) for r in milestones)
    finally:
        conn.close()

    # /turn/regenerate clears the outgoing take's rows before the rerun.
    from api.routers.play import _purge_turn_rows

    _purge_turn_rows(live, 3, "regenerate_purge")

    # Regen draft B: bump generation + switch active draft + new nonce.
    threads.clear()
    bump_analyst_generation()
    live["_regen_nonce"] = "nonce-b"
    GAME_SESSION["turn_log"][-1]["active_draft_index"] = 1
    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _analyst_b)
    snap_b = copy.deepcopy(live)

    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "draft b",
            "memory_session_id": "regen-iso",
            "active_draft_index": 1,
        },
        context_snapshot=snap_b,
        turn_no=3,
    )
    threads[0]()

    conn = _connect()
    try:
        mood = conn.execute(
            """
            SELECT value FROM attributes
            WHERE session_id = ? AND key = 'status.mood' AND superseded_by IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        assert mood is not None and mood["value"] == "happy"
        milestones = conn.execute(
            """
            SELECT content FROM events
            WHERE session_id = ? AND turn_number = 3 AND type = 'milestone'
            """,
            (sid,),
        ).fetchall()
        assert not any("Draft A only" in str(r["content"]) for r in milestones)
    finally:
        conn.close()

    # Draft A diagnostics/context should remain on draft 0; B on draft 1.
    latest = GAME_SESSION["turn_log"][-1]
    assert latest["active_draft_index"] == 1
    d1 = latest["drafts"][1]["diagnostics"]["analyst_pipeline"]
    assert d1.get("deferred_state_merged") is True
    runtime = latest.get("_runtime") or {}
    assert len(runtime.get("draft_contexts") or []) >= 2

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_switched_away_worker_fills_slot_not_live_sqlite(isolated_mem, monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, current_analyst_generation, mark_analyst_idle
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import create_entity, ensure_memory_event_id, get_entity_id_by_name

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()

    live = _live_ctx(4)
    live["state_manager"] = _FakeSM()
    enable_event_sourced_mode(live)
    sid = ensure_memory_event_id(live)
    create_entity("Ren Carver", "character", world_id="test")
    ren_eid = get_entity_id_by_name("Ren Carver", world_id="test")

    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-slot"
    GAME_SESSION["analyst_generation"] = 0
    snap0 = copy.deepcopy(live)
    snap1 = copy.deepcopy(live)
    snap1["scene"] = "Kitchen"
    GAME_SESSION["turn_log"] = [
        {
            "turn": 4,
            "active_draft_index": 0,
            "drafts": [
                {"panels": [], "diagnostics": {}, "scene": "Practice room"},
                {"panels": [], "diagnostics": {}, "scene": "Kitchen"},
            ],
            "_runtime": {
                "turn": 4,
                "user_input": "go",
                "pre_context": copy.deepcopy(live),
                "draft_contexts": [snap0, snap1],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]

    def _analyst_a(*_a, **_k):
        return {
            "status": "success",
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "entity": "Ren Carver",
                        "attribute": "status.mood",
                        "new_value": "annoyed",
                        "committed": True,
                        "_entity_id": ren_eid,
                    }
                ],
                "vitals_applied": {},
            },
        }

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-slot")
    monkeypatch.setattr(
        "engine.roster_merge.merge_character_roster_from_snapshot",
        lambda *a, **k: True,
    )
    threads = []
    _patch_deferred_llm_stubs(monkeypatch)
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _analyst_a)

    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "draft a",
            "memory_session_id": "regen-iso",
            "active_draft_index": 0,
        },
        context_snapshot=copy.deepcopy(snap0),
        turn_no=4,
    )
    GAME_SESSION["turn_log"][-1]["active_draft_index"] = 1
    gen_before = current_analyst_generation()
    threads[0]()
    assert current_analyst_generation() == gen_before

    conn = _connect()
    try:
        mood = conn.execute(
            """
            SELECT value FROM attributes
            WHERE session_id = ? AND key = 'status.mood' AND superseded_by IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        assert mood is None
    finally:
        conn.close()

    d0 = GAME_SESSION["turn_log"][-1]["drafts"][0]
    ledger = (d0.get("diagnostics") or {}).get("analyst_pipeline") or {}
    assert ledger.get("ese_ledger", {}).get("applied_ops")
    assert GAME_SESSION["context"]["scene"] == "Practice room"

    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked

    payload = _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=0))
    assert payload["active_draft_index"] == 0
    assert current_analyst_generation() == gen_before

    conn = _connect()
    try:
        mood = conn.execute(
            """
            SELECT value FROM attributes
            WHERE session_id = ? AND key = 'status.mood' AND superseded_by IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        assert mood is not None and mood["value"] == "annoyed"
    finally:
        conn.close()

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_draft_select_does_not_wait_or_bump_while_worker_busy(isolated_mem, monkeypatch):
    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import (
        GAME_SESSION,
        current_analyst_generation,
        mark_analyst_busy,
        mark_analyst_idle,
    )
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import ensure_memory_event_id

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()

    live = _live_ctx(6)
    live["state_manager"] = _FakeSM()
    enable_event_sourced_mode(live)
    ensure_memory_event_id(live)
    ctx0 = copy.deepcopy(live)
    ctx1 = copy.deepcopy(live)
    ctx1["scene"] = "Bedroom"
    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-select"
    GAME_SESSION["analyst_generation"] = 3
    GAME_SESSION["turn_log"] = [
        {
            "turn": 6,
            "active_draft_index": 0,
            "drafts": [
                {"panels": [], "diagnostics": {"analyst_pipeline": {"deferred": True}}, "scene": "Practice room"},
                {"panels": [], "diagnostics": {"analyst_pipeline": {"status": "success", "ese_ledger": {"applied_ops": []}}}, "scene": "Bedroom"},
            ],
            "_runtime": {
                "turn": 6,
                "user_input": "x",
                "pre_context": copy.deepcopy(live),
                "draft_contexts": [ctx0, ctx1],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]

    monkeypatch.setattr("api.play_runtime.autosave_game_session_turn_log", lambda: "save-select")
    job = mark_analyst_busy(draft_index=0, generation=3)
    try:
        gen_before = current_analyst_generation()
        payload = _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=1))
        assert current_analyst_generation() == gen_before
        assert payload["active_draft_index"] == 1
        assert payload.get("pending_analyst") is False
        assert payload.get("scene") == "Bedroom"
    finally:
        mark_analyst_idle(job)

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def _pending_draft_select_session():
    """Two still-deferred takes on the latest turn. Live context is take 0."""
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live = _live_ctx(6)
    live["state_manager"] = _FakeSM()
    ctx0 = copy.deepcopy(live)
    ctx1 = copy.deepcopy(live)
    ctx1["scene"] = "Bedroom"
    pending = {"deferred": True, "reason": "queued_background"}
    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-select-pending"
    GAME_SESSION["analyst_generation"] = 3
    GAME_SESSION["turn_log"] = [
        {
            "turn": 6,
            "active_draft_index": 0,
            "drafts": [
                {
                    "panels": [],
                    "diagnostics": {"analyst_pipeline": dict(pending)},
                    "scene": "Practice room",
                },
                {
                    "panels": [],
                    "diagnostics": {"analyst_pipeline": dict(pending)},
                    "scene": "Bedroom",
                },
            ],
            "_runtime": {
                "turn": 6,
                "user_input": "x",
                "pre_context": copy.deepcopy(live),
                "draft_contexts": [ctx0, ctx1],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]
    return saved


def test_draft_select_bumps_other_inflight_before_empty_purge(monkeypatch):
    """Selecting a pending take must invalidate a different in-flight extract first."""
    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import GAME_SESSION, current_analyst_generation, mark_analyst_busy, mark_analyst_idle

    saved = _pending_draft_select_session()
    calls = []

    def _replace(**kwargs):
        calls.append(
            {
                "generation": current_analyst_generation(),
                "ledger": kwargs.get("ese_ledger"),
            }
        )
        return True

    monkeypatch.setattr("api.routers.play.replace_turn_analyst_ledger", _replace)
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-select-pending")
    job = mark_analyst_busy(draft_index=0, generation=3)
    try:
        payload = _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=1))
        assert current_analyst_generation() == 4
        assert GAME_SESSION["context"]["_analyst_generation"] == 4
        assert calls == [{"generation": 4, "ledger": {}}]
        assert payload["active_draft_index"] == 1
        assert payload.get("pending_analyst") is False
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_draft_select_restores_the_previous_take_when_save_fails(monkeypatch):
    """A failed save must not leave the live session on the take the player did not keep."""
    from fastapi import HTTPException

    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = _pending_draft_select_session()
    ledgers = []

    def _replace(**kwargs):
        ledgers.append(kwargs.get("ese_ledger"))
        return True

    monkeypatch.setattr("api.routers.play.replace_turn_analyst_ledger", _replace)
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: None)
    try:
        with pytest.raises(HTTPException) as exc:
            _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=1))
        assert exc.value.status_code == 500
        assert GAME_SESSION["turn_log"][-1]["active_draft_index"] == 0
        assert GAME_SESSION["context"]["scene"] == "Practice room"
        assert ledgers == [{}, {}]
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_draft_select_does_not_rebump_a_stale_worker(monkeypatch):
    """A worker whose generation already mismatches cannot commit; do not bump again."""
    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import GAME_SESSION, current_analyst_generation, mark_analyst_busy, mark_analyst_idle

    saved = _pending_draft_select_session()
    calls = []

    def _replace(**kwargs):
        calls.append(kwargs.get("ese_ledger"))
        return True

    monkeypatch.setattr("api.routers.play.replace_turn_analyst_ledger", _replace)
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-select-pending")
    job = mark_analyst_busy(draft_index=0, generation=1)
    try:
        _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=1))
        assert current_analyst_generation() == 3
        assert GAME_SESSION["context"]["_analyst_generation"] == 3
        assert calls == [{}]
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_draft_select_keeps_inflight_rows_for_the_selected_take(monkeypatch):
    """Do not empty-purge the take whose extract is still allowed to commit."""
    from api.routers.play import TurnDraftSelectRequest, _select_turn_draft_locked
    from api.state import GAME_SESSION, current_analyst_generation, mark_analyst_busy, mark_analyst_idle

    saved = _pending_draft_select_session()
    calls = []
    monkeypatch.setattr(
        "api.routers.play.replace_turn_analyst_ledger",
        lambda **_k: calls.append(_k) or True,
    )
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-select-pending")
    job = mark_analyst_busy(draft_index=1, generation=3)
    try:
        payload = _select_turn_draft_locked(TurnDraftSelectRequest(draft_index=1))
        assert current_analyst_generation() == 3
        assert calls == []
        assert payload["active_draft_index"] == 1
        assert payload.get("pending_analyst") is True
        assert payload.get("scene") == "Bedroom"
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_draft_without_player_location_is_not_a_scene_commit():
    import api.play_runtime as pr

    live = {
        "scene": "Burger joint",
        "user_character": "Jordan Reed",
        "characters": [
            {"name": "Jordan Reed", "is_player": True, "character_id": "jordan"},
        ],
    }
    assert not pr._draft_committed_player_location({"ese_ledger": {"applied_ops": []}}, live)
    assert pr._draft_committed_player_location(
        {
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "entity": "Jordan Reed",
                        "attribute": "location.current",
                        "new_value": "Door",
                        "committed": True,
                    }
                ]
            }
        },
        live,
    )


def test_replace_turn_analyst_ledger_helper(isolated_mem):
    import api.play_runtime as pr
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import create_entity, ensure_memory_event_id, get_entity_id_by_name

    live = _live_ctx(2)
    enable_event_sourced_mode(live)
    sid = ensure_memory_event_id(live)
    create_entity("Ren Carver", "character", world_id="test")
    eid = get_entity_id_by_name("Ren Carver", world_id="test")

    assert pr.replace_turn_analyst_ledger(
        live_ctx=live,
        ese_ledger={
            "applied_ops": [
                {
                    "type": "attribute",
                    "entity": "Ren Carver",
                    "attribute": "status.mood",
                    "new_value": "annoyed",
                    "committed": True,
                    "_entity_id": eid,
                },
                {
                    "type": "milestone",
                    "content": "first",
                    "committed": True,
                },
            ]
        },
        turn_no=2,
    )

    assert pr.replace_turn_analyst_ledger(
        live_ctx=live,
        ese_ledger={
            "applied_ops": [
                {
                    "type": "attribute",
                    "entity": "Ren Carver",
                    "attribute": "status.mood",
                    "new_value": "calm",
                    "committed": True,
                    "_entity_id": eid,
                },
            ]
        },
        turn_no=2,
    )

    conn = _connect()
    try:
        mood = conn.execute(
            """
            SELECT value FROM attributes
            WHERE session_id = ? AND key = 'status.mood' AND superseded_by IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        assert mood["value"] == "calm"
        assert (
            conn.execute(
                "SELECT COUNT(*) AS n FROM events WHERE session_id = ? AND type = 'milestone'",
                (sid,),
            ).fetchone()["n"]
            == 0
        )
    finally:
        conn.close()


def test_deferred_analyst_keeps_pipeline_scene_without_location_commit(isolated_mem, monkeypatch):
    """Regen draft with no location extract must not inherit another draft's scene via merge."""
    import api.play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()

    live = _live_ctx(4)
    live["scene"] = "Bar"
    live["state_manager"] = _FakeSM()
    live["_regen_nonce"] = "nonce-b"
    snap = copy.deepcopy(live)
    snap["scene"] = "Practice room"
    snap["_regen_nonce"] = "nonce-b"

    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-scene-pin"
    GAME_SESSION["analyst_generation"] = 1
    GAME_SESSION["turn_log"] = [
        {
            "turn": 4,
            "active_draft_index": 1,
            "user_input": "test",
            "drafts": [
                {"panels": [], "diagnostics": {}, "scene": "Bar"},
                {"panels": [], "diagnostics": {}, "scene": "Practice room"},
            ],
            "_runtime": {
                "turn": 4,
                "user_input": "test",
                "pre_context": {"scene": "Practice room", "_rehydrate_world": "test"},
                "draft_contexts": [copy.deepcopy(live), copy.deepcopy(snap)],
            },
        }
    ]

    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-scene-pin")
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: True)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda ctx: 1)
    # Without this the captured Thread also swallows the extract pool's worker.
    _patch_deferred_llm_stubs(monkeypatch)
    analyst_calls = []

    def _poison_scene(_msg, ctx, *_a, **_k):
        analyst_calls.append(1)
        ctx["scene"] = "Bar"
        return {
            "status": "skipped",
            "extractions": [],
            "ese_ledger": {"applied_ops": []},
            "vitals_applied": {},
        }

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _poison_scene)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "x",
            "memory_session_id": "regen-iso",
            "active_draft_index": 1,
        },
        context_snapshot=copy.deepcopy(snap),
        turn_no=4,
    )
    assert threads
    threads[0]()

    assert analyst_calls == [1]
    assert GAME_SESSION["context"]["scene"] == "Practice room"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_hud_context_prefers_active_draft_runtime_scene():
    from api.play_runtime import hud_context_for_session_live

    ctx = {"scene": "Bar", "world": "test"}
    turn_log = [
        {
            "turn": 2,
            "active_draft_index": 1,
            "_runtime": {
                "turn": 2,
                "user_input": "x",
                "pre_context": {"scene": "Garage", "_rehydrate_world": "test"},
                "draft_contexts": [
                    {"scene": "Bar", "_rehydrate_world": "test", "state_manager": _FakeSM()},
                    {"scene": "Practice room", "_rehydrate_world": "test", "state_manager": _FakeSM()},
                ],
            },
            "drafts": [{}, {}],
        }
    ]
    hud = hud_context_for_session_live(ctx, turn_log)
    assert hud["scene"] == "Practice room"


def test_finalize_regenerate_sets_the_save_gate_before_the_analyst(monkeypatch):
    from api.routers.play import _finalize_regenerate
    from api.state import GAME_SESSION

    seen = []

    def _launch(**kwargs):
        row = GAME_SESSION["turn_log"][-1]
        seen.append(row.get("durable_save"))

    monkeypatch.setattr("api.routers.play.launch_deferred_analyst", _launch)
    monkeypatch.setattr(
        "api.play_runtime.sanitize_characters_for_client",
        lambda chars, *_a, **_k: copy.deepcopy(chars),
    )
    monkeypatch.setattr("engine.ledger_view.project_play_ledger", lambda *_a, **_k: None)
    monkeypatch.setattr("engine.systems_view.project_play_systems", lambda *_a, **_k: {})

    def _run(save_result, prior_flag):
        pre = {
            "turn_count": 4,
            "scene": "Apartment",
            "_rehydrate_world": "test",
            "characters": [{"name": "Ren Carver", "character_id": "ren_carver"}],
            "chrono": {"day": 1, "minutes": 600},
            "global_inventory": [],
            "world_state": "",
        }
        runtime = {
            "turn": 4,
            "user_input": "again",
            "pre_context": copy.deepcopy(pre),
            "draft_contexts": [copy.deepcopy(pre)],
        }
        GAME_SESSION.clear()
        GAME_SESSION["context"] = copy.deepcopy(pre)
        GAME_SESSION["session_id"] = "save-regen-gate"
        GAME_SESSION["analyst_generation"] = 0
        GAME_SESSION["turn_log"] = [{
            "turn": 4,
            "user_input": "again",
            "active_draft_index": 0,
            "durable_save": prior_flag,
            "drafts": [{"panels": [], "diagnostics": {}, "scene": "Apartment"}],
            "_runtime": runtime,
        }]
        GAME_SESSION["latest_turn_runtime"] = runtime
        monkeypatch.setattr(
            "api.routers.play._autosave_game_session_turn_log",
            lambda: save_result,
        )
        _finalize_regenerate(
            {
                "panels": [],
                "narration_text": "Again.",
                "characters": copy.deepcopy(pre["characters"]),
                "scene": "Apartment",
                "world_state": "",
                "chrono": pre["chrono"],
                "global_inventory": [],
                "diagnostics": {
                    "analyst_pipeline": {"deferred": True},
                    "_deferred_analyst_payload": {"message": "x"},
                },
            },
            base_ctx=copy.deepcopy(pre),
            runtime=runtime,
            latest_entry=GAME_SESSION["turn_log"][0],
            regen_attempt=1,
        )

    saved = dict(GAME_SESSION)
    try:
        _run("save-regen-gate", False)
        _run(None, True)
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)

    assert seen == [True, False]


def test_finalize_regenerate_keeps_pipeline_scene_with_place_receipt(monkeypatch):
    """Regen must not wipe a narrator sublocation while leaving ``scene_move`` on the draft."""
    from api.routers.play import _finalize_regenerate
    from api.state import GAME_SESSION

    pre = {
        "turn_count": 4,
        "scene": "Apartment",
        "_rehydrate_world": "test",
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver"}],
        "combat_active": False,
        "chrono": {"day": 1, "minutes": 600},
        "global_inventory": [],
        "world_state": "",
        "user_character": "Jordan Reed",
    }
    moved = copy.deepcopy(pre)
    moved["scene"] = "Kitchen"
    moved["_regen_nonce"] = "seed-kitchen"

    runtime = {
        "turn": 4,
        "user_input": "I walk into the kitchen.",
        "pre_context": copy.deepcopy(pre),
        "draft_contexts": [copy.deepcopy(pre)],
    }
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = copy.deepcopy(pre)
    GAME_SESSION["session_id"] = "save-regen-scene"
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION["turn_log"] = [
        {
            "turn": 4,
            "user_input": "I walk into the kitchen.",
            "active_draft_index": 0,
            "drafts": [{"panels": [], "diagnostics": {}, "scene": "Apartment"}],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime

    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-regen-scene")
    monkeypatch.setattr("api.routers.play.launch_deferred_analyst", lambda **_k: None)
    monkeypatch.setattr(
        "api.play_runtime.sanitize_characters_for_client",
        lambda chars, *_a, **_k: copy.deepcopy(chars),
    )
    monkeypatch.setattr("engine.ledger_view.project_play_ledger", lambda *_a, **_k: None)
    monkeypatch.setattr("engine.systems_view.project_play_systems", lambda *_a, **_k: {})

    turn_data = {
        "panels": [],
        "narration_text": "You step into the kitchen.",
        "characters": copy.deepcopy(moved["characters"]),
        "scene": "Kitchen",
        "world_state": "",
        "chrono": moved["chrono"],
        "global_inventory": [],
        "diagnostics": {
            "analyst_pipeline": {"deferred": True, "reason": "queued_background"},
            "scene_move": {"label": "Kitchen", "previous": "Apartment", "source": "narrator"},
            "_deferred_analyst_payload": {"message": "x", "memory_session_id": "n/a"},
        },
    }

    payload = _finalize_regenerate(
        turn_data,
        base_ctx=moved,
        runtime=runtime,
        latest_entry=GAME_SESSION["turn_log"][0],
        regen_attempt=1,
    )

    assert payload.get("scene") == "Kitchen"
    assert GAME_SESSION["context"].get("scene") == "Kitchen"
    slots = (GAME_SESSION["turn_log"][0].get("_runtime") or {}).get("draft_contexts") or []
    assert slots[-1]["scene"] == "Kitchen"
    draft = GAME_SESSION["turn_log"][0]["drafts"][-1]
    assert draft.get("scene") == "Kitchen"
    assert (draft.get("diagnostics") or {}).get("scene_move", {}).get("label") == "Kitchen"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_finalize_regenerate_drops_mismatched_place_receipt(monkeypatch):
    from api.routers.play import _finalize_regenerate
    from api.state import GAME_SESSION

    pre = {
        "turn_count": 5,
        "scene": "Apartment",
        "_rehydrate_world": "test",
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver"}],
        "combat_active": False,
        "chrono": {"day": 1, "minutes": 600},
        "global_inventory": [],
        "world_state": "",
        "user_character": "Jordan Reed",
    }
    runtime = {
        "turn": 5,
        "user_input": "I stay put.",
        "pre_context": copy.deepcopy(pre),
        "draft_contexts": [copy.deepcopy(pre)],
    }
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = copy.deepcopy(pre)
    GAME_SESSION["session_id"] = "save-regen-stale-place"
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "user_input": "I stay put.",
            "active_draft_index": 0,
            "drafts": [{"panels": [], "diagnostics": {}, "scene": "Apartment"}],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime

    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-regen-stale-place")
    monkeypatch.setattr("api.routers.play.launch_deferred_analyst", lambda **_k: None)
    monkeypatch.setattr(
        "api.play_runtime.sanitize_characters_for_client",
        lambda chars, *_a, **_k: copy.deepcopy(chars),
    )
    monkeypatch.setattr("engine.ledger_view.project_play_ledger", lambda *_a, **_k: None)
    monkeypatch.setattr("engine.systems_view.project_play_systems", lambda *_a, **_k: {})

    stuck = copy.deepcopy(pre)
    stuck["_regen_nonce"] = "seed-stale"
    turn_data = {
        "panels": [],
        "narration_text": "Nothing moves.",
        "characters": copy.deepcopy(pre["characters"]),
        "scene": "Apartment",
        "world_state": "",
        "chrono": pre["chrono"],
        "global_inventory": [],
        "diagnostics": {
            "analyst_pipeline": {"deferred": True, "reason": "queued_background"},
            "scene_move": {"label": "Kitchen", "previous": "Apartment", "source": "narrator"},
            "_deferred_analyst_payload": {"message": "x", "memory_session_id": "n/a"},
        },
    }

    _finalize_regenerate(
        turn_data,
        base_ctx=stuck,
        runtime=runtime,
        latest_entry=GAME_SESSION["turn_log"][0],
        regen_attempt=1,
    )
    draft = GAME_SESSION["turn_log"][0]["drafts"][-1]
    assert draft.get("scene") == "Apartment"
    assert "scene_move" not in (draft.get("diagnostics") or {})

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_finalize_regenerate_enriches_sync_vitals_for_hud(monkeypatch):
    """Regen payload must carry the new draft's HP immediately (not wait on analyst)."""
    from api.routers.play import _finalize_regenerate
    from api.state import GAME_SESSION

    pre = {
        "turn_count": 3,
        "scene": "Practice room",
        "_rehydrate_world": "test",
        "characters": [
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "state": {"stats": {"hp": 100, "max_hp": 100}},
            }
        ],
        "combat_active": False,
        "chrono": {"day": 1, "minutes": 600},
        "global_inventory": [],
        "world_state": "",
        "user_character": "Jordan Reed",
    }
    damaged = copy.deepcopy(pre)
    damaged["characters"][0]["state"]["stats"]["hp"] = 95
    damaged["combat_active"] = True

    restored = copy.deepcopy(pre)
    restored["_regen_nonce"] = "seed-2"
    restored["combat_active"] = False

    runtime = {
        "turn": 3,
        "user_input": "I punch Ren.",
        "pre_context": copy.deepcopy(pre),
        "draft_contexts": [copy.deepcopy(damaged)],
    }
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = copy.deepcopy(damaged)
    GAME_SESSION["session_id"] = "save-regen-vitals"
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION["turn_log"] = [
        {
            "turn": 3,
            "user_input": "I punch Ren.",
            "active_draft_index": 0,
            "drafts": [
                {
                    "panels": [],
                    "diagnostics": {},
                    "characters": copy.deepcopy(damaged["characters"]),
                    "scene": "Practice room",
                }
            ],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime

    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-regen-vitals")
    monkeypatch.setattr("api.routers.play.launch_deferred_analyst", lambda **_k: None)
    monkeypatch.setattr(
        "api.play_runtime.sanitize_characters_for_client",
        lambda chars, *_a, **_k: copy.deepcopy(chars),
    )
    monkeypatch.setattr("api.play_runtime.project_play_ledger", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(
        "engine.ledger_view.project_play_ledger",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "engine.systems_view.project_play_systems",
        lambda *_a, **_k: {"combat_active": False},
    )

    turn_data = {
        "panels": [],
        "narration_text": "You miss.",
        "characters": copy.deepcopy(restored["characters"]),
        "scene": "Practice room",
        "world_state": "",
        "chrono": restored["chrono"],
        "global_inventory": [],
        "diagnostics": {
            "analyst_pipeline": {"deferred": True, "reason": "queued_background"},
            "dpr": {"combat_active": False, "mode": "social"},
            "_deferred_analyst_payload": {
                "message": "x",
                "memory_session_id": "n/a",
            },
        },
    }

    payload = _finalize_regenerate(
        turn_data,
        base_ctx=restored,
        runtime=runtime,
        latest_entry=GAME_SESSION["turn_log"][0],
        regen_attempt=1,
    )

    ren = next(c for c in (payload.get("characters") or []) if c.get("name") == "Ren Carver")
    assert ren["state"]["stats"]["hp"] == 100
    live_ren = next(
        c for c in (GAME_SESSION["context"].get("characters") or []) if c.get("name") == "Ren Carver"
    )
    assert live_ren["state"]["stats"]["hp"] == 100
    assert GAME_SESSION["context"].get("combat_active") is False
    slots = (GAME_SESSION["turn_log"][0].get("_runtime") or {}).get("draft_contexts") or []
    assert len(slots) == 2
    assert slots[0]["characters"][0]["state"]["stats"]["hp"] == 95
    assert slots[1]["characters"][0]["state"]["stats"]["hp"] == 100

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_prepare_regenerate_seeds_pre_context_scene_not_active_draft():
    from api.routers.play import TurnRegenerateRequest, _prepare_regenerate
    from api.state import GAME_SESSION

    pre = {
        "turn_count": 3,
        "scene": "Garage",
        "_rehydrate_world": "test",
        "characters": [],
    }
    runtime = {
        "turn": 3,
        "user_input": "Head out.",
        "pre_context": copy.deepcopy(pre),
        "draft_contexts": [
            {"scene": "Bar", "_rehydrate_world": "test"},
            {"scene": "Practice room", "_rehydrate_world": "test"},
        ],
    }
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = {"scene": "Practice room", "turn_count": 3}
    GAME_SESSION["turn_log"] = [
        {
            "turn": 3,
            "user_input": "Head out.",
            "drafts": [{"panels": [], "diagnostics": {}}],
            "active_draft_index": 1,
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime

    _user, base_ctx, *_rest = _prepare_regenerate(TurnRegenerateRequest())
    assert base_ctx.get("scene") == "Garage"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
