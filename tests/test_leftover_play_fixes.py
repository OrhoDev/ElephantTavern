"""Rewind drops later memory, embeddings wait for commit, a cut-off stream is not saved."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from engine.agenda_manager import (
    complete_session_agenda,
    get_session_agendas,
    hydrate_session_agendas,
    seed_entity_agendas,
)
from engine.ese_apply import persist_applied_ese_ops
from engine.memory.schema import _connect
from engine.memory_store import create_entity, ensure_schema, log_event
from engine.pipeline.turn_narration_stage import NarrationStages


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def test_snapshot_rewind_without_a_slot_keeps_later_rows(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    eid = create_entity("Hero", "character", world_id="rewind_world")
    seed_entity_agendas(eid, [{"goal": "Win the duel", "agenda_key": "win_duel"}])
    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-save",
        "turn_count": 8,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Dojo",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    from engine.memory_store import ensure_memory_event_id

    sid = int(ensure_memory_event_id(ctx))
    hydrate_session_agendas(sid, "rewind_world")
    assert complete_session_agenda(sid, eid, "win_duel", 7, world_id="rewind_world")
    log_event(sid, 4, "turn", "The duel is still going.")
    later = log_event(sid, 8, "turn", "Hero won and left town.")

    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-save"
    GAME_SESSION["turn_log"] = [
        {"turn": n, "user_input": "go", "panels": [{"type": "narration", "text": f"beat {n}"}]}
        for n in range(1, 9)
    ]
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: None)
    monkeypatch.setattr(
        "api.routers.session_timeline.replace_session_turn_index",
        lambda *_a, **_k: None,
    )
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(5)
        assert exc.value.status_code == 400
        assert "no saved snapshot" in str(exc.value.detail)
        assert GAME_SESSION["context"] is ctx
        assert int(GAME_SESSION["context"]["turn_count"]) == 8
        assert len(GAME_SESSION["turn_log"]) == 8
    finally:
        GAME_SESSION.clear()

    conn = _connect()
    try:
        row = conn.execute("SELECT id FROM events WHERE id = ?", (later,)).fetchone()
    finally:
        conn.close()
    assert row is not None
    statuses = {
        str(a.get("agenda_key")): a.get("status")
        for a in get_session_agendas(sid, "rewind_world", include_done=True, prompt_visible_only=False)
    }
    assert statuses.get("win_duel") == "done"


def test_event_sourced_rewind_installs_stored_draft_not_replay(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    def _replay(*_a, **_k):
        raise AssertionError("checkpoint replay must not restore this rewind")

    monkeypatch.setattr("engine.memory.replay.apply_event_sourced_rewind", _replay)
    replaced = []

    def _replace(**kwargs):
        replaced.append(kwargs)
        return True

    monkeypatch.setattr("api.routers.session_timeline.replace_turn_analyst_ledger", _replace)
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: None)
    monkeypatch.setattr(
        "api.routers.session_timeline.replace_session_turn_index",
        lambda *_a, **_k: None,
    )

    jack = {"name": "Jordan Reed", "character_id": "jordan_reed"}
    kim = {"name": "Ren Carver", "character_id": "ren_carver"}
    slot = {
        "scene": "Second Cup",
        "characters": [jack, kim],
        "chrono": {"phase": "afternoon"},
        "world_state": "Coffee paid.",
        "global_inventory": [],
        "turn_count": 5,
        "memory_mode": "event_sourced",
        "memory_session_id": "rewind-slot",
    }
    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-slot",
        "memory_mode": "event_sourced",
        "turn_count": 8,
        "characters": [jack],
        "history": [],
        "event_log": [],
        "scene": "Sidewalk",
        "chrono": {"phase": "night"},
        "world_state": "Ren is gone.",
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    turns = []
    for n in range(1, 9):
        row = {
            "turn": n,
            "user_input": "go",
            "panels": [{"type": "narration", "text": f"beat {n}"}],
        }
        if n == 5:
            row["active_draft_index"] = 0
            row["drafts"] = [{
                "diagnostics": {
                    "analyst_pipeline": {
                        "status": "success",
                        "ese_ledger": {"applied_ops": []},
                    }
                }
            }]
            row["_runtime"] = {
                "turn": 5,
                "user_input": "go",
                "pre_context": dict(slot),
                "draft_contexts": [slot],
            }
        turns.append(row)

    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-slot"
    GAME_SESSION["turn_log"] = turns
    try:
        payload = _timeline_apply_to_active(5)
    finally:
        GAME_SESSION.clear()

    names = [c.get("name") for c in payload["characters"]]
    assert "Ren Carver" in names
    assert payload["scene"] == "Second Cup"
    assert payload["scene_display"]
    assert payload["world_state"] == "Coffee paid."
    assert payload["chrono"]["phase"] == "afternoon"
    assert replaced and replaced[0]["turn_no"] == 5
    assert "Jordan Reed" in names


def test_snapshot_rewind_without_a_slot_does_not_persist(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION

    def _boom(*_a, **_k):
        raise AssertionError("rewind without a slot must not trim memory")

    monkeypatch.setattr("engine.memory.replay.purge_session_memory_after_turn", _boom)
    ctx = {
        "memory_session_id": "rewind-fail",
        "turn_count": 3,
        "characters": [],
        "history": [],
        "event_log": [],
        "state_manager": SimpleNamespace(world_name="w", config={}),
    }
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-fail"
    GAME_SESSION["turn_log"] = [{"turn": 1}, {"turn": 2}, {"turn": 3}]
    persisted = {"n": 0}

    def _persist(_pkg):
        persisted["n"] += 1

    monkeypatch.setattr("engine.session_store.persist_session", _persist)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(1)
        assert exc.value.status_code == 400
        assert "no saved snapshot" in str(exc.value.detail)
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 3
    finally:
        GAME_SESSION.clear()


def _event_exists(event_id) -> bool:
    conn = _connect()
    try:
        row = conn.execute("SELECT id FROM events WHERE id = ?", (int(event_id),)).fetchone()
        return row is not None
    finally:
        conn.close()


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


def _rewind_turns(last, *, snapshot_at=None, slot=None):
    turns = []
    for n in range(1, last + 1):
        row = {
            "turn": n,
            "user_input": "go",
            "panels": [{"type": "narration", "text": f"beat {n}"}],
        }
        if snapshot_at is not None and n == snapshot_at and isinstance(slot, dict):
            row["active_draft_index"] = 0
            row["drafts"] = [{
                "diagnostics": {
                    "analyst_pipeline": {
                        "status": "success",
                        "ese_ledger": {"applied_ops": [{"type": "milestone", "content": "kept"}]},
                    }
                }
            }]
            row["_runtime"] = {
                "turn": n,
                "user_input": "go",
                "pre_context": dict(slot),
                "draft_contexts": [slot],
            }
        turns.append(row)
    return turns


def test_failed_ledger_rewind_keeps_forward_rows(mem, monkeypatch):
    """Ledger replace fails before the forward purge. Those rows stay, and the save is unchanged."""
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-ledger-fail",
        "memory_mode": "event_sourced",
        "turn_count": 20,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Later",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    forward = log_event(sid, 20, "turn", "still in the future")
    slot = dict(ctx)
    slot["turn_count"] = 12
    slot["scene"] = "Earlier"

    monkeypatch.setattr(
        "api.routers.session_timeline.replace_turn_analyst_ledger",
        lambda **_kwargs: False,
    )
    persisted = {"n": 0}
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: persisted.__setitem__("n", persisted["n"] + 1))
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-ledger-fail"
    GAME_SESSION["turn_log"] = _rewind_turns(20, snapshot_at=12, slot=slot)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(12)
        detail = str(exc.value.detail)
        assert exc.value.status_code == 500
        assert _event_exists(forward)
        assert "not changed" in detail
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 20
    finally:
        GAME_SESSION.clear()


def test_failed_event_sourced_replay_keeps_forward_rows(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-replay-fail",
        "memory_mode": "event_sourced",
        "turn_count": 20,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Later",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    forward = log_event(sid, 20, "turn", "still in the future")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("replay broke")

    monkeypatch.setattr("engine.memory.replay.replay_events", _boom)
    persisted = {"n": 0}
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: persisted.__setitem__("n", persisted["n"] + 1))
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-replay-fail"
    GAME_SESSION["turn_log"] = _rewind_turns(20)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(12)
        detail = str(exc.value.detail)
        assert exc.value.status_code == 500
        assert _event_exists(forward)
        assert "not changed" in detail
        assert "trimmed" not in detail.lower()
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 20
    finally:
        GAME_SESSION.clear()


def test_trim_failure_after_replay_does_not_claim_the_save_was_unchanged(mem, monkeypatch):
    from api.routers.session_timeline import _timeline_apply_to_active
    from api.state import GAME_SESSION
    from engine.memory.replay import write_checkpoint
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "world": "rewind_world",
        "memory_session_id": "rewind-trim-fail",
        "memory_mode": "event_sourced",
        "turn_count": 12,
        "characters": [{"name": "Hero"}],
        "history": [],
        "event_log": [],
        "scene": "Earlier",
        "chrono": {},
        "global_inventory": [],
        "state_manager": SimpleNamespace(world_name="rewind_world", config={}),
    }
    sid = int(ensure_memory_event_id(ctx))
    write_checkpoint(ctx, turn_number=12)
    forward = log_event(sid, 20, "turn", "still in the future")
    ctx["turn_count"] = 20
    ctx["scene"] = "Later"

    def _boom(*_args, **_kwargs):
        raise RuntimeError("archive trim failed")

    monkeypatch.setattr("engine.memory.archive.purge_archive_after_turn", _boom)
    persisted = {"n": 0}
    monkeypatch.setattr("engine.session_store.persist_session", lambda _pkg: persisted.__setitem__("n", persisted["n"] + 1))
    GAME_SESSION.clear()
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "rewind-trim-fail"
    GAME_SESSION["turn_log"] = _rewind_turns(20)
    try:
        with pytest.raises(HTTPException) as exc:
            _timeline_apply_to_active(12)
        detail = str(exc.value.detail)
        assert exc.value.status_code == 500
        assert detail == "Memory could not be trimmed."
        assert "not changed" not in detail
        assert _event_exists(forward)
        assert persisted["n"] == 0
        assert GAME_SESSION["context"]["turn_count"] == 20
    finally:
        GAME_SESSION.clear()


def test_failed_anchor_replace_keeps_previous_rows(mem, monkeypatch):
    """The replacement write and the anchor delete commit together.

    When the write fails after the delete has run, the transaction rolls back
    and the previous anchor rows are still there.
    """
    from api.play_runtime import replace_turn_analyst_ledger
    from engine.memory_store import ensure_memory_event_id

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


def test_milestone_embed_starts_only_after_commit(mem, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "engine.memory.retrieval._embed_and_store_event",
        lambda *args, **_kwargs: calls.append(args),
    )
    sid_ctx = {"memory_session_id": "embed-ok", "world": "w"}
    from engine.memory_store import ensure_memory_event_id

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
    from engine.memory_store import ensure_memory_event_id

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
    from engine.memory_store import ensure_memory_event_id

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


def test_stream_interrupted_is_a_failed_turn_not_saved_prose():
    stage = NarrationStages()
    stage.stream_events = None
    stage.tc = SimpleNamespace(
        context={
            "token_economy": {"skip_narration_few_shot": True},
            "inference": {},
            "characters": [],
            "user_character": "Hero",
            "history": [],
            "scene": "Dojo",
            "system": "",
            "turn_count": 1,
            "important": [],
            "max_his_size": 5,
            "systems": {},
            "state_manager": SimpleNamespace(
                world_name="rewind_world",
                config={},
                world_rules={},
                techniques={},
                characters={},
            ),
        },
        sampling=None,
        routing_config={},
        verdict="",
        tier="social",
        user_input="I wait.",
        npc_decisions="",
        state=SimpleNamespace(),
        diagnostics={},
        narration_document=None,
        response="",
        final_output="",
        result=None,
        early_exit=False,
        turn_p_tokens=0,
        turn_c_tokens=0,
        status="",
    )

    async def _cut(_prompt, _system, _kw):
        stage.tc.diagnostics["stream_interrupted"] = {"error": "socket reset"}
        stage.tc.response = '{"narration": "The gate begins to'
        return stage.tc.response, ""

    stage._narrator_llm_call = _cut
    asyncio.run(stage._stage_llm_narration())
    assert stage.tc.early_exit is True
    assert stage.tc.result["error"] == "Narration was cut off; the turn was not saved."
    assert "gate begins" not in stage.tc.result["error"]
