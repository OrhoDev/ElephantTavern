"""Deferred analyst idle wait — next turn must see a finished merge."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    mark_analyst_idle,
    release_session_mutation,
    wait_analyst_idle,
)


from tests.helpers.deferred_llm import patch_deferred_llm_stubs as _patch_deferred_llm_stubs


class _CapturingThread:
    def __init__(self, sink):
        self._sink = sink

    def __call__(self, target=None, daemon=None, **_kwargs):
        self._sink.append(target)
        return type("_Handle", (), {"start": lambda _self: None})()


def test_wait_analyst_idle_is_true_when_no_worker():
    mark_analyst_idle()
    assert wait_analyst_idle(timeout=0.05) is True


def test_deferred_worker_merges_before_idle(monkeypatch):
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "wait-merge",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-wait"
    GAME_SESSION["turn_log"] = [{"turn": 5, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 0

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-wait")

    def _pipeline(message, context, ask_fn, **kwargs):
        context["combat_active"] = True
        return {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {"type": "combat_state", "combat_active": True, "committed": True}
                ]
            },
            "vitals_applied": {},
        }

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}]
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "wait-merge"},
        context_snapshot=snap,
        turn_no=5,
    )
    assert wait_analyst_idle(timeout=0.05) is False
    threads[0]()
    assert wait_analyst_idle(timeout=0.05) is True
    assert live_ctx.get("combat_active") is True

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_deferred_worker_preserves_turn_diagnostics(monkeypatch):
    """Analyst overlay must not wipe turn-time keys like memory_retrieval."""
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "diag-keep",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
    }
    prior_diag = {
        "memory_retrieval": {"hit_count": 2, "bm25_hits": 2, "mode": "hybrid"},
        "nce": {"activated": ["ash_veil"]},
        "llm_stages": {"narrator": True, "intent": True},
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-diag"
    GAME_SESSION["turn_log"] = [{
        "turn": 5,
        "active_draft_index": 0,
        "diagnostics": dict(prior_diag),
        "drafts": [{
            "panels": [],
            "scene": "Hall",
            "diagnostics": dict(prior_diag),
        }],
        "durable_save": True,
    }]
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION["latest_turn_runtime"] = {
        "draft_contexts": [dict(live_ctx)],
    }

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-diag")

    def _pipeline(message, context, ask_fn, **kwargs):
        return {
            "extractions": [],
            "ese_ledger": {"applied_ops": []},
            "vitals_applied": {},
        }

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}]
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "diag-keep"},
        context_snapshot=snap,
        turn_no=5,
    )
    threads[0]()
    assert wait_analyst_idle(timeout=0.05) is True

    entry = GAME_SESSION["turn_log"][-1]
    diag = entry.get("diagnostics") or {}
    assert diag.get("memory_retrieval", {}).get("hit_count") == 2
    assert diag.get("nce", {}).get("activated") == ["ash_veil"]
    assert diag.get("llm_stages", {}).get("narrator") is True
    assert isinstance(diag.get("analyst_pipeline"), dict)
    assert diag.get("deferred_state_merged") is True
    draft_diag = ((entry.get("drafts") or [{}])[0]).get("diagnostics") or {}
    assert draft_diag.get("memory_retrieval", {}).get("hit_count") == 2
    assert isinstance(draft_diag.get("analyst_pipeline"), dict)

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_unsaved_turn_does_not_let_the_analyst_commit(monkeypatch):
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "wait-merge",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-wait"
    GAME_SESSION["turn_log"] = [{
        "turn": 5,
        "active_draft_index": 0,
        "diagnostics": {},
        "durable_save": False,
    }]
    GAME_SESSION["analyst_generation"] = 0

    writes = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: writes.append("checkpoint"))

    def _pipeline(message, context, ask_fn, **kwargs):
        context["combat_active"] = True
        return {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {"type": "combat_state", "combat_active": True, "committed": True}
                ]
            },
            "vitals_applied": {},
        }

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr(
        "engine.ese_apply.persist_applied_ese_ops",
        lambda *a, **k: writes.append("persist"),
    )
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}]
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "wait-merge"},
        context_snapshot=snap,
        turn_no=5,
    )
    threads[0]()
    assert writes == []
    assert live_ctx.get("combat_active") is False

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_generation_bump_keeps_spawn_against_pre_spawn_snapshot(monkeypatch):
    import api.play_runtime as pr
    from api.state import bump_analyst_generation

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    jordan = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    matthew = {
        "name": "Gate Rival",
        "character_id": "matthew_patel",
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    live_ctx = {
        "turn_count": 8,
        "memory_session_id": "spawn-keep",
        "characters": [jordan, matthew],
        "scene": "Hot Dog Cart",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-spawn"
    GAME_SESSION["turn_log"] = [{"turn": 8, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 1

    def _pipeline(message, context, ask_fn, **kwargs):
        return {"extractions": [], "ese_ledger": {"applied_ops": []}, "vitals_applied": {}}

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_after_turn", lambda *a, **k: None)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = {
        "turn_count": 8,
        "memory_session_id": "spawn-keep",
        "characters": [dict(jordan)],
        "scene": "Hot Dog Cart",
        "combat_active": False,
    }
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "spawn-keep"},
        context_snapshot=snap,
        turn_no=8,
    )
    bump_analyst_generation()
    threads[0]()
    names = [c["name"] for c in live_ctx["characters"]]
    assert "Gate Rival" in names

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_invalidate_before_turn_bumps_generation_when_worker_busy():
    from api.routers import play as play_mod

    saved_gen = GAME_SESSION.get("analyst_generation")
    from api.state import mark_analyst_busy

    GAME_SESSION["analyst_generation"] = 3
    GAME_SESSION.setdefault("context", {})["_analyst_generation"] = 3
    job = mark_analyst_busy(generation=3)
    try:
        import asyncio

        asyncio.run(play_mod._invalidate_stale_analyst_before_turn())
        assert GAME_SESSION["analyst_generation"] == 4
    finally:
        mark_analyst_idle(job)
        GAME_SESSION["analyst_generation"] = saved_gen


def test_coalesce_launch_while_worker_busy_chains_latest(monkeypatch):
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "coalesce",
        "characters": [],
        "scene": "Hall",
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-coalesce"
    GAME_SESSION["turn_log"] = [{"turn": 5, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 0

    calls = []

    def _pipeline(message, context, ask_fn, **kwargs):
        calls.append(int(context.get("turn_count") or 0))
        return {
            "extractions": [],
            "ese_ledger": {"applied_ops": []},
            "vitals_applied": {},
        }

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-coalesce")

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))

    snap5 = dict(live_ctx)
    pr.launch_deferred_analyst(
        deferred_payload={"message": "t5", "memory_session_id": "coalesce"},
        context_snapshot=snap5,
        turn_no=5,
    )
    assert len(threads) == 1

    live_ctx["turn_count"] = 6
    GAME_SESSION["turn_log"] = [{"turn": 6, "active_draft_index": 0, "diagnostics": {}}]
    snap6 = dict(live_ctx)
    pr.launch_deferred_analyst(
        deferred_payload={"message": "t6", "memory_session_id": "coalesce"},
        context_snapshot=snap6,
        turn_no=6,
    )
    assert len(threads) == 1

    threads[0]()
    assert len(threads) == 2
    threads[1]()
    assert wait_analyst_idle(timeout=0.05) is True
    assert calls == [6]

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_await_timeout_bumps_generation_and_409s(monkeypatch):
    from api.routers import play as play_mod

    saved_gen = GAME_SESSION.get("analyst_generation")
    GAME_SESSION["analyst_generation"] = 3
    GAME_SESSION.setdefault("context", {})["_analyst_generation"] = 3

    async def _never_idle(timeout=None):
        return False

    monkeypatch.setattr(play_mod, "await_idle_analyst", _never_idle)

    with pytest.raises(HTTPException) as caught:
        import asyncio

        asyncio.run(play_mod._await_prior_analyst())
    assert caught.value.status_code == 409
    assert GAME_SESSION["analyst_generation"] == 4

    GAME_SESSION["analyst_generation"] = saved_gen


def test_deferred_publish_holds_the_mutation_guard(monkeypatch):
    """Merge runs only after acquire_session_mutation; idle stays clear until release."""
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "lock-merge",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-lock"
    GAME_SESSION["turn_log"] = [{"turn": 5, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 0

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-lock")
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: {"extractions": [], "ese_ledger": {"applied_ops": []}, "vitals_applied": {}},
    )
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)

    held = {"during_persist": False}

    def _persist(*_a, **_k):
        try:
            acquire_session_mutation("probe")
        except SessionBusyError:
            held["during_persist"] = True
        else:
            release_session_mutation()

    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", _persist)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "lock-merge"},
        context_snapshot=dict(live_ctx),
        turn_no=5,
    )
    threads[0]()
    assert held["during_persist"] is True
    acquire_session_mutation("after")
    release_session_mutation()

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_select_turn_draft_route_does_not_wait_analyst_idle(monkeypatch):
    """Public draft select must not call the 180s idle wait even while a worker is busy."""
    import copy
    import time

    from api.routers.play import TurnDraftSelectRequest, select_turn_draft
    from api.state import mark_analyst_busy

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()

    live = {
        "scene": "Hall",
        "turn_count": 5,
        "characters": [],
        "memory_session_id": "select-nowait",
    }
    ctx0 = copy.deepcopy(live)
    ctx1 = copy.deepcopy(live)
    ctx1["scene"] = "Bedroom"
    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-select-nowait"
    GAME_SESSION["analyst_generation"] = 2
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "active_draft_index": 0,
            "drafts": [
                {"panels": [], "diagnostics": {}, "scene": "Hall"},
                {"panels": [], "diagnostics": {}, "scene": "Bedroom"},
            ],
            "_runtime": {
                "turn": 5,
                "user_input": "x",
                "pre_context": copy.deepcopy(live),
                "draft_contexts": [ctx0, ctx1],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]
    monkeypatch.setattr("api.play_runtime.autosave_game_session_turn_log", lambda: "save-select-nowait")

    def _must_not_wait(*_a, **_k):
        raise AssertionError("draft select must not wait on analyst idle")

    monkeypatch.setattr("api.routers.play.wait_analyst_idle", _must_not_wait)
    monkeypatch.setattr("api.routers.play._wait_prior_analyst_sync", _must_not_wait)

    job = mark_analyst_busy(draft_index=0, generation=2)
    try:
        started = time.monotonic()
        payload = select_turn_draft(TurnDraftSelectRequest(draft_index=1))
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        assert payload["active_draft_index"] == 1
        assert payload.get("scene") == "Bedroom"
        assert payload.get("pending_analyst") is False
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_patch_latest_clones_runtime_without_state_manager_handles(monkeypatch):
    import threading

    from api.routers.play import TurnPatchLatestRequest, patch_latest_turn
    from api.state import mark_analyst_idle

    class _FakeStateManager:
        world_name = "mira_ashford"
        _lock = threading.RLock()

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live = {
        "scene": "Hall",
        "turn_count": 5,
        "characters": [],
        "history": ["hi", "There."],
        "state_manager": _FakeStateManager(),
    }
    runtime_ctx = dict(live)
    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-patch-clone"
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "user_input": "hi",
            "active_draft_index": 0,
            "drafts": [
                {
                    "panels": [{"type": "narration", "text": "There."}],
                    "narration_text": "There.",
                    "diagnostics": {},
                }
            ],
            "_runtime": {
                "turn": 5,
                "user_input": "hi",
                "pre_context": runtime_ctx,
                "draft_contexts": [runtime_ctx],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]
    monkeypatch.setattr("api.play_runtime.autosave_game_session_turn_log", lambda: "save-patch-clone")
    monkeypatch.setattr(
        "api.routers.play._coerce_latest_runtime",
        lambda _entry: GAME_SESSION["latest_turn_runtime"],
    )
    payload = patch_latest_turn(
        TurnPatchLatestRequest(panels=[{"type": "narration", "text": "Edited prose."}])
    )
    stored = GAME_SESSION["turn_log"][-1]["_runtime"]
    assert "state_manager" not in (stored.get("pre_context") or {})
    assert "Edited prose." in str((payload.get("drafts") or [{}])[0].get("narration_text") or "")
    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_patch_latest_does_not_wait_and_bumps_on_latest(monkeypatch):
    import copy
    import time

    from api.routers.play import TurnPatchLatestRequest, patch_latest_turn
    from api.state import current_analyst_generation, mark_analyst_busy

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()

    live = {
        "scene": "Hall",
        "turn_count": 5,
        "characters": [],
        "history": ["hi", "There."],
        "memory_session_id": "patch-nowait",
    }
    GAME_SESSION["context"] = live
    GAME_SESSION["session_id"] = "save-patch-nowait"
    GAME_SESSION["analyst_generation"] = 7
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "user_input": "hi",
            "active_draft_index": 0,
            "drafts": [
                {
                    "panels": [{"type": "narration", "text": "There."}],
                    "narration_text": "There.",
                    "diagnostics": {},
                }
            ],
            "_runtime": {
                "turn": 5,
                "user_input": "hi",
                "draft_contexts": [copy.deepcopy(live)],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]
    monkeypatch.setattr("api.play_runtime.autosave_game_session_turn_log", lambda: "save-patch-nowait")
    monkeypatch.setattr(
        "api.routers.play._coerce_latest_runtime",
        lambda _entry: {
            "turn": 5,
            "user_input": "hi",
            "pre_context": {},
            "draft_contexts": [{}],
        },
    )

    def _must_not_wait(*_a, **_k):
        raise AssertionError("turn edit must not wait on analyst idle")

    monkeypatch.setattr("api.routers.play.wait_analyst_idle", _must_not_wait)
    monkeypatch.setattr("api.routers.play._wait_prior_analyst_sync", _must_not_wait)

    job = mark_analyst_busy(draft_index=0, generation=7)
    try:
        gen_before = current_analyst_generation()
        started = time.monotonic()
        payload = patch_latest_turn(
            TurnPatchLatestRequest(panels=[{"type": "narration", "text": "Edited."}])
        )
        assert time.monotonic() - started < 1.0
        assert current_analyst_generation() == gen_before + 1
        assert "Edited." in str((payload.get("drafts") or [{}])[0].get("narration_text") or payload)
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_patch_latest_restores_the_prose_when_save_fails(monkeypatch):
    from fastapi import HTTPException

    from api.routers.play import TurnPatchLatestRequest, patch_latest_turn
    from api.state import current_analyst_generation

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["analyst_generation"] = 3
    GAME_SESSION["context"] = {
        "scene": "Hall",
        "turn_count": 5,
        "characters": [],
        "history": ["hi", "There."],
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "user_input": "hi",
            "active_draft_index": 0,
            "drafts": [
                {
                    "panels": [{"type": "narration", "text": "There."}],
                    "narration_text": "There.",
                    "diagnostics": {},
                }
            ],
        }
    ]
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: None)
    try:
        with pytest.raises(HTTPException) as exc:
            patch_latest_turn(
                TurnPatchLatestRequest(panels=[{"type": "narration", "text": "Edited."}])
            )
        assert exc.value.status_code == 500
        prose = GAME_SESSION["turn_log"][-1]["drafts"][0]["narration_text"]
        assert prose == "There."
        assert GAME_SESSION["context"]["history"] == ["hi", "There."]
        assert current_analyst_generation() == 3
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_forward_send_keeps_prior_beat_mood_and_place(monkeypatch):
    """A later send does not drop the previous beat's committed mood or place."""
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    ren = {
        "name": "Ren",
        "character_id": "ren",
        "state": {"status": {"mood": "calm"}},
        "location": {"current": "Hall"},
    }
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "late-keep",
        "characters": [ren],
        "scene": "Hall",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-late"
    GAME_SESSION["turn_log"] = [
        {"turn": 5, "active_draft_index": 0, "diagnostics": {}},
        {"turn": 6, "active_draft_index": 0, "diagnostics": {}},
    ]
    GAME_SESSION["analyst_generation"] = 0

    def _pipeline(message, context, ask_fn, **kwargs):
        return {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "attribute": "status.mood",
                        "entity": "Ren",
                        "new_value": "angry",
                        "committed": True,
                    },
                    {
                        "type": "attribute",
                        "attribute": "location.current",
                        "entity": "Ren",
                        "new_value": "Kitchen",
                        "committed": True,
                    },
                    {
                        "type": "relation",
                        "subject": "Ren",
                        "valence": "wary",
                        "committed": True,
                    },
                ]
            },
            "vitals_applied": {},
        }

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-late")

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = {
        "turn_count": 5,
        "memory_session_id": "late-keep",
        "characters": [dict(ren)],
        "scene": "Hall",
    }
    pr.launch_deferred_analyst(
        deferred_payload={"message": "t5", "memory_session_id": "late-keep"},
        context_snapshot=snap,
        turn_no=5,
    )
    live_ctx["turn_count"] = 6
    threads[0]()
    status = ren["state"]["status"]
    assert status["mood"] == "calm"
    # Turn 6 already owns the live session, so turn 5's relation does not
    # write stance onto the current roster. Place still applies: the scene
    # was not moved by the newer turn.
    assert "stance" not in status
    assert ren["location"]["current"] == "Kitchen"
    assert live_ctx["scene"] == "Hall"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_forward_send_keeps_a_newer_scene(monkeypatch):
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    ren = {
        "name": "Ren",
        "character_id": "ren",
        "state": {"status": {"mood": "calm"}},
        "location": {"current": "Hall"},
    }
    live_ctx = {
        "turn_count": 6,
        "memory_session_id": "late-scene",
        "characters": [ren],
        "scene": "Street",
        "_explicit_location_move_turn": 6,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-late-scene"
    GAME_SESSION["turn_log"] = [
        {"turn": 5, "active_draft_index": 0, "diagnostics": {}},
        {"turn": 6, "active_draft_index": 0, "diagnostics": {}},
    ]
    GAME_SESSION["analyst_generation"] = 0
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "attribute": "status.mood",
                        "entity": "Ren",
                        "new_value": "angry",
                        "committed": True,
                    },
                    {
                        "type": "attribute",
                        "attribute": "location.current",
                        "entity": "Ren",
                        "new_value": "Kitchen",
                        "committed": True,
                    },
                ]
            },
            "vitals_applied": {},
        },
    )
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-late-scene")
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={"message": "t5", "memory_session_id": "late-scene"},
        context_snapshot={
            "turn_count": 5,
            "memory_session_id": "late-scene",
            "characters": [dict(ren)],
            "scene": "Hall",
        },
        turn_no=5,
    )
    threads[0]()
    assert ren["state"]["status"]["mood"] == "calm"
    assert ren["location"]["current"] == "Hall"
    assert live_ctx["scene"] == "Street"

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def test_coalesce_fifo_runs_both_turns(monkeypatch):
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "fifo",
        "characters": [],
        "scene": "Hall",
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-fifo"
    GAME_SESSION["turn_log"] = [
        {"turn": 5, "active_draft_index": 0, "diagnostics": {}},
        {"turn": 6, "active_draft_index": 0, "diagnostics": {}},
    ]
    GAME_SESSION["analyst_generation"] = 0
    calls = []

    def _pipeline(message, context, ask_fn, **kwargs):
        calls.append(int(context.get("turn_count") or 0))
        return {"extractions": [], "ese_ledger": {"applied_ops": []}, "vitals_applied": {}}

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-fifo")
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={"message": "t5", "memory_session_id": "fifo"},
        context_snapshot=dict(live_ctx),
        turn_no=5,
    )
    live_ctx["turn_count"] = 6
    snap6 = dict(live_ctx)
    snap6["turn_count"] = 6
    pr.launch_deferred_analyst(
        deferred_payload={"message": "t6", "memory_session_id": "fifo"},
        context_snapshot=snap6,
        turn_no=6,
    )
    assert len(threads) == 1
    threads[0]()
    assert len(threads) == 2
    threads[1]()
    assert calls == [5, 6]

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
    mark_analyst_idle()


def _drain_captured_workers(threads):
    index = 0
    while index < len(threads):
        threads[index]()
        index += 1


def test_coalesce_overflow_keeps_every_turn(monkeypatch):
    """A full pending queue must not drop an earlier turn's analyst job."""
    import api.play_runtime as pr
    from api.state import clear_coalesced_analyst

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    clear_coalesced_analyst()
    live_ctx = {
        "turn_count": 1,
        "memory_session_id": "overflow",
        "characters": [],
        "scene": "Hall",
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-overflow"
    GAME_SESSION["turn_log"] = [
        {"turn": n, "active_draft_index": 0, "diagnostics": {}} for n in range(1, 7)
    ]
    GAME_SESSION["analyst_generation"] = 0
    calls = []

    def _pipeline(message, context, ask_fn, **kwargs):
        calls.append(int(context.get("turn_count") or 0))
        return {"extractions": [], "ese_ledger": {"applied_ops": []}, "vitals_applied": {}}

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-overflow")
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    try:
        pr.launch_deferred_analyst(
            deferred_payload={"message": "t1", "memory_session_id": "overflow"},
            context_snapshot={"turn_count": 1, "memory_session_id": "overflow", "scene": "Hall", "characters": []},
            turn_no=1,
        )
        assert len(threads) == 1
        for turn_no in range(2, 7):
            live_ctx["turn_count"] = turn_no
            pr.launch_deferred_analyst(
                deferred_payload={"message": f"t{turn_no}", "memory_session_id": "overflow"},
                context_snapshot={
                    "turn_count": turn_no,
                    "memory_session_id": "overflow",
                    "scene": "Hall",
                    "characters": [],
                },
                turn_no=turn_no,
            )
        assert len(threads) == 1
        _drain_captured_workers(threads)
        assert calls == [1, 2, 3, 4, 5, 6]
        assert wait_analyst_idle(timeout=0.05) is True
    finally:
        clear_coalesced_analyst()
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_late_merge_does_not_clobber_live_combat_stance_or_relation(monkeypatch):
    """Turn 5's deferred job must not rewrite turn 6's live combat, stance, or relation."""
    import api.play_runtime as pr

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    ren = {
        "name": "Ren",
        "character_id": "ren",
        "state": {"status": {"stance": "steady", "mood": "calm"}},
        "location": {"current": "Street"},
    }
    live_ctx = {
        "turn_count": 6,
        "memory_session_id": "late-guard",
        "characters": [ren],
        "scene": "Street",
        "combat_active": False,
        "_explicit_location_move_turn": 6,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-late-guard"
    GAME_SESSION["turn_log"] = [
        {"turn": 5, "active_draft_index": 0, "diagnostics": {}},
        {"turn": 6, "active_draft_index": 0, "diagnostics": {}},
    ]
    GAME_SESSION["analyst_generation"] = 0
    persisted = []

    def _pipeline(message, context, ask_fn, **kwargs):
        return {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {"type": "combat_state", "combat_active": True, "committed": True},
                    {
                        "type": "relation",
                        "subject": "Ren",
                        "valence": "wary",
                        "committed": True,
                    },
                    {
                        "type": "attribute",
                        "attribute": "status.stance",
                        "entity": "Ren",
                        "new_value": "hostile",
                        "committed": True,
                    },
                ]
            },
            "vitals_applied": {},
        }

    def _persist(ese_ledger, context, session_id=None, turn_number=0, **kwargs):
        ops = (ese_ledger or {}).get("applied_ops") or []
        persisted.append(
            {
                "turn": int(turn_number),
                "types": [op.get("type") for op in ops if isinstance(op, dict)],
            }
        )

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", _persist)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-late-guard")
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    try:
        pr.launch_deferred_analyst(
            deferred_payload={"message": "t5", "memory_session_id": "late-guard"},
            context_snapshot={
                "turn_count": 5,
                "memory_session_id": "late-guard",
                "characters": [
                    {
                        "name": "Ren",
                        "character_id": "ren",
                        "state": {"status": {"stance": "steady", "mood": "calm"}},
                        "location": {"current": "Street"},
                    }
                ],
                "scene": "Hall",
                "combat_active": False,
            },
            turn_no=5,
        )
        threads[0]()
        assert live_ctx["combat_active"] is False
        assert ren["state"]["status"]["stance"] == "steady"
        assert ren["location"]["current"] == "Street"
        assert persisted and persisted[0]["turn"] == 5
        assert "combat_state" in persisted[0]["types"]
        assert "relation" in persisted[0]["types"]
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_lock_timeout_retains_completed_extract(monkeypatch):
    """A publish-lock timeout requeues the finished extract for one more attempt."""
    import api.play_runtime as pr
    from api.state import SessionBusyError, clear_coalesced_analyst

    _patch_deferred_llm_stubs(monkeypatch)
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    clear_coalesced_analyst()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "lock-retry",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "combat_active": False,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-lock-retry"
    GAME_SESSION["turn_log"] = [{"turn": 5, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 3
    acquires = {"n": 0}
    pipelines = []

    def _acquire(operation="deferred analyst", blocking=False, timeout=0.0):
        acquires["n"] += 1
        if acquires["n"] == 1:
            raise SessionBusyError("timeline load")
        return None

    def _pipeline(message, context, ask_fn, **kwargs):
        pipelines.append(int(context.get("turn_count") or 0))
        context["combat_active"] = True
        return {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {"type": "combat_state", "combat_active": True, "committed": True}
                ]
            },
            "vitals_applied": {},
        }

    monkeypatch.setattr("api.deferred_analyst.acquire_session_mutation", _acquire)
    monkeypatch.setattr("api.deferred_analyst.release_session_mutation", lambda: None)
    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _pipeline)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-lock-retry")
    # The background reader starts after the analyst. This test counts analyst workers.
    monkeypatch.setattr("engine.memory.turn_notes.schedule_turn_notes", lambda _ctx: False)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    try:
        pr.launch_deferred_analyst(
            deferred_payload={"message": "x", "memory_session_id": "lock-retry"},
            context_snapshot=dict(live_ctx),
            turn_no=5,
        )
        assert len(threads) == 1
        threads[0]()
        assert len(threads) == 2
        assert pipelines == [5]
        assert live_ctx["combat_active"] is False
        threads[1]()
        assert pipelines == [5]
        assert acquires["n"] == 2
        assert len(threads) == 2
        assert live_ctx["combat_active"] is True
    finally:
        clear_coalesced_analyst()
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_bump_without_turn_number_keeps_queued_jobs():
    """Empty or unparsable turn logs must not drop other turns' analyst jobs."""
    from api.state import (
        bump_analyst_generation,
        clear_coalesced_analyst,
        set_coalesced_analyst,
        take_coalesced_analyst,
    )

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    clear_coalesced_analyst()

    def _queue_pair():
        clear_coalesced_analyst()
        set_coalesced_analyst({"message": "t4"}, {"turn_count": 4}, 4)
        set_coalesced_analyst({"message": "t5"}, {"turn_count": 5}, 5)

    def _queued_turns():
        turns = []
        while True:
            job = take_coalesced_analyst()
            if not job:
                return turns
            turns.append(int(job.get("turn_no") or 0))

    try:
        GAME_SESSION["context"] = {}
        GAME_SESSION["turn_log"] = []
        _queue_pair()
        bump_analyst_generation()
        assert _queued_turns() == [4, 5]

        GAME_SESSION["turn_log"] = [{"turn": "not-a-turn", "active_draft_index": 0}]
        _queue_pair()
        bump_analyst_generation()
        assert _queued_turns() == [4, 5]

        GAME_SESSION["turn_log"] = [{"active_draft_index": 0}]
        _queue_pair()
        bump_analyst_generation()
        assert _queued_turns() == [4, 5]

        GAME_SESSION["turn_log"] = [
            {"turn": 4, "active_draft_index": 0},
            {"turn": 5, "active_draft_index": 0},
        ]
        _queue_pair()
        bump_analyst_generation()
        assert _queued_turns() == [4]
    finally:
        clear_coalesced_analyst()
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()
