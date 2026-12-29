"""Turn commit boundary: failed turns and discarded drafts leave no RAM or SQLite residue."""

from __future__ import annotations

import asyncio
import copy

import pytest
from fastapi import HTTPException

from engine.memory_store import ensure_schema
from engine.memory.schema import _connect

TURN = 4
WORLD = "test"


class _FakeSM:
    world_name = WORLD
    config = {}


class _CapturingThread:
    def __init__(self, bucket):
        self._bucket = bucket

    def __call__(self, target=None, daemon=None, **_kwargs):
        self._bucket.append(target)
        return type("_Handle", (), {"start": lambda _self: None})()


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    from api.state import GAME_SESSION, mark_analyst_idle

    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    yield
    mark_analyst_idle()
    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def _ctx(turn: int) -> dict:
    from engine.memory.policy import enable_event_sourced_mode

    ctx = {
        "turn_count": turn,
        "memory_session_id": "commit-boundary",
        "world": WORLD,
        "world_id": WORLD,
        "characters": [
            {
                "name": "Hero",
                "character_id": "hero",
                "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 80}, "cooldowns": {}},
            }
        ],
        "scene": "Dojo",
        "combat_active": False,
        "chrono": {},
        "global_inventory": [],
        "world_state": "",
        "event_log": [],
        "history": [],
        "user_character": "Hero",
        "systems": {},
        "state_manager": _FakeSM(),
    }
    enable_event_sourced_mode(ctx)
    return ctx


def _sid(ctx) -> int:
    from engine.memory_store import ensure_memory_event_id

    return int(ensure_memory_event_id(ctx))


def _push_vitals(ctx, turn: int) -> None:
    from engine.memory_store import push_state_to_db

    push_state_to_db(ctx["characters"][0], session_id=ctx["memory_session_id"], turn_number=turn, world_id=WORLD)


def _count(sql: str, *params) -> int:
    conn = _connect()
    try:
        return int(conn.execute(sql, params).fetchone()[0])
    finally:
        conn.close()


def _attr_rows(sid: int, turn: int) -> int:
    return _count("SELECT COUNT(*) FROM attributes WHERE session_id = ? AND turn_number = ?", sid, turn)


def _milestones(sid: int, turn: int, text: str) -> int:
    return _count(
        "SELECT COUNT(*) FROM events WHERE session_id = ? AND turn_number = ? AND content LIKE ?",
        sid,
        turn,
        f"%{text}%",
    )


def _install_live(ctx) -> None:
    from api.state import GAME_SESSION
    from engine.memory_store import create_entity

    create_entity("Hero", "character", world_id=WORLD)
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = "save-boundary"
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION.setdefault("turn_log", [])


def _spend_energy_and_move(ctx) -> None:
    hero = ctx["characters"][0]
    hero["state"]["stats"]["energy"] -= 30
    hero["state"]["cooldowns"]["Black Flash"] = 3
    ctx["scene"] = "Rooftop"


class _NarrationFailPipeline:
    """Pre-narration mechanics already applied, then the narrator hard-fails."""

    def __init__(self, user_input, context, sampling=None, stream_events=None, defer_analyst=False):
        self.ctx = context

    async def run(self):
        _spend_energy_and_move(self.ctx)
        return {"error": "Narrator returned empty output.", "diagnostics": {"narration_failed": {"reason": "empty"}}}


class _PostSyncFailPipeline(_NarrationFailPipeline):
    """Narration advanced the turn and post-sync pushed rows before the turn failed."""

    async def run(self):
        _spend_energy_and_move(self.ctx)
        self.ctx["turn_count"] += 1
        _push_vitals(self.ctx, self.ctx["turn_count"])
        return {"error": "Pipeline error: RuntimeError", "diagnostics": {}}


def _run_turn(stream: bool, monkeypatch=None):
    from api.routers.play import TurnRequest, play_turn

    if monkeypatch is not None:
        monkeypatch.setattr("api.routers.play.require_inference_backend", lambda: None)

    async def _go():
        resp = await play_turn(TurnRequest(user_input="I use Black Flash and leap", stream=stream))
        if stream:
            chunks = [c async for c in resp.body_iterator]
            return chunks
        return resp

    return asyncio.run(_go())


@pytest.mark.parametrize("stream", [False, True])
def test_narration_failure_restores_energy_cooldown_and_scene(mem, monkeypatch, stream):
    from api.state import GAME_SESSION

    ctx = _ctx(TURN - 1)
    _install_live(ctx)
    monkeypatch.setattr("engine.pipeline.TurnPipeline", _NarrationFailPipeline)

    out = _run_turn(stream, monkeypatch)
    if not stream:
        assert "error" in out

    live = GAME_SESSION["context"]
    hero = live["characters"][0]
    assert hero["state"]["stats"]["energy"] == 80
    assert hero["state"]["cooldowns"] == {}
    assert live["scene"] == "Dojo"
    assert live["turn_count"] == TURN - 1
    assert GAME_SESSION.get("turn_log") == []


@pytest.mark.parametrize("stream", [False, True])
def test_failed_turn_purges_rows_written_for_its_turn_number(mem, monkeypatch, stream):
    from api.state import GAME_SESSION

    ctx = _ctx(TURN - 1)
    _install_live(ctx)
    sid = _sid(ctx)
    _push_vitals(ctx, TURN - 1)
    monkeypatch.setattr("engine.pipeline.TurnPipeline", _PostSyncFailPipeline)

    _run_turn(stream, monkeypatch)

    assert _attr_rows(sid, TURN) == 0
    assert _attr_rows(sid, TURN - 1) > 0
    assert GAME_SESSION["context"]["turn_count"] == TURN - 1
    assert GAME_SESSION["context"]["characters"][0]["state"]["stats"]["energy"] == 80


def test_cancelled_turn_purges_rows_and_restores_ram(mem):
    from api.routers.play import _rollback_uncommitted_turn
    from api.state import GAME_SESSION, deepcopy_context

    ctx = _ctx(TURN - 1)
    _install_live(ctx)
    sid = _sid(ctx)
    rollback = deepcopy_context(ctx)
    _spend_energy_and_move(ctx)
    ctx["turn_count"] = TURN
    _push_vitals(ctx, TURN)

    _rollback_uncommitted_turn(False, rollback)

    assert GAME_SESSION["context"] is rollback
    assert _attr_rows(sid, TURN) == 0


def test_rule_blocked_turn_is_persisted_not_rolled_back(mem, monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    class _RuleBlockPipeline(_NarrationFailPipeline):
        async def run(self):
            self.ctx["scene"] = "Blocked hall"
            return {
                "blocked": True,
                "scene": self.ctx["scene"],
                "panels": [{"type": "system", "subtype": "rule_block", "text": "Blocked"}],
                "narration_text": "",
                "characters": self.ctx["characters"],
                "turn_count": self.ctx["turn_count"],
                "diagnostics": {"rule_violation": {"rule": "No flying"}},
            }

    ctx = _ctx(TURN - 1)
    _install_live(ctx)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-boundary")
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda _ctx: False)
    monkeypatch.setattr("engine.pipeline.TurnPipeline", _RuleBlockPipeline)

    out = _run_turn(False, monkeypatch)

    assert "error" not in out
    assert GAME_SESSION["context"]["scene"] == "Blocked hall"
    assert len(GAME_SESSION["turn_log"]) == 1


def _seed_regen_session(monkeypatch):
    """Latest turn with draft A's analyst ledger + checkpoint already in SQLite."""
    import api.play_runtime as pr
    from api.state import GAME_SESSION
    from engine.memory_store import memory_transaction

    pre = _ctx(TURN - 1)
    live = _ctx(TURN)
    _install_live(live)
    sid = _sid(live)
    ledger_a = {"applied_ops": [{"type": "milestone", "content": "Draft A only milestone", "committed": True}]}
    assert pr.replace_turn_analyst_ledger(live_ctx=live, ese_ledger=ledger_a, turn_no=TURN)
    with memory_transaction() as conn:
        conn.execute(
            "INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at)"
            " VALUES (?, ?, 1, '{}', 0)",
            (sid, TURN),
        )
    runtime = {
        "turn": TURN,
        "user_input": "Where is Mira?",
        "pre_context": pre,
        "draft_contexts": [live],
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": TURN,
            "user_input": "Where is Mira?",
            "active_draft_index": 0,
            "drafts": [
                {
                    "panels": [{"type": "narration", "text": "Draft A prose"}],
                    "narration_text": "Draft A prose",
                    "diagnostics": {"analyst_pipeline": {"status": "success", "ese_ledger": ledger_a}},
                }
            ],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime

    checkpoints = []
    monkeypatch.setattr("api.routers.play._autosave_game_session_turn_log", lambda: "save-boundary")
    monkeypatch.setattr("api.routers.play.write_turn_checkpoint", lambda c: checkpoints.append(c) or True)
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda c: checkpoints.append(c) or True)

    def _no_deferred(**_kwargs):
        raise AssertionError("no deferred analyst expected")

    monkeypatch.setattr("api.routers.play.launch_deferred_analyst", _no_deferred)
    return sid, checkpoints


class _RegenPipeline(_NarrationFailPipeline):
    async def run(self):
        self.ctx["turn_count"] += 1
        _push_vitals(self.ctx, self.ctx["turn_count"])
        return {
            "scene": self.ctx["scene"],
            "panels": [{"type": "narration", "text": "Draft B prose"}],
            "narration_text": "Draft B prose",
            "characters": self.ctx["characters"],
            "turn_count": self.ctx["turn_count"],
            "diagnostics": {"analyst_skip": {"skipped": True, "reason": "continuation_turn"}},
        }


def test_regenerate_without_deferred_analyst_purges_old_draft_ledger(mem, monkeypatch):
    from api.routers.play import TurnRegenerateRequest, _regenerate_turn_locked

    sid, checkpoints = _seed_regen_session(monkeypatch)
    assert _milestones(sid, TURN, "Draft A only") == 1
    monkeypatch.setattr("engine.pipeline.TurnPipeline", _RegenPipeline)

    payload = asyncio.run(_regenerate_turn_locked(TurnRegenerateRequest()))

    assert payload["active_draft_index"] == 1
    assert _milestones(sid, TURN, "Draft A only") == 0
    assert _count("SELECT COUNT(*) FROM checkpoints WHERE session_id = ? AND turn_number = ?", sid, TURN) == 0
    assert _attr_rows(sid, TURN) > 0
    assert len(checkpoints) == 1


def test_failed_regenerate_restores_active_draft_rows(mem, monkeypatch):
    from api.routers.play import TurnRegenerateRequest, _regenerate_turn_locked
    from api.state import GAME_SESSION

    sid, checkpoints = _seed_regen_session(monkeypatch)
    monkeypatch.setattr("engine.pipeline.TurnPipeline", _PostSyncFailPipeline)

    with pytest.raises(HTTPException):
        asyncio.run(_regenerate_turn_locked(TurnRegenerateRequest()))

    assert _milestones(sid, TURN, "Draft A only") == 1
    assert GAME_SESSION["turn_log"][-1]["active_draft_index"] == 0
    assert len(GAME_SESSION["turn_log"][-1]["drafts"]) == 1
    assert len(checkpoints) == 1


def test_deferred_extract_failure_keeps_post_sync_vitals(mem, monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    live = _ctx(TURN)
    _install_live(live)
    sid = _sid(live)
    _push_vitals(live, TURN)
    GAME_SESSION["turn_log"] = [
        {
            "turn": TURN,
            "active_draft_index": 0,
            "drafts": [{"narration_text": "stub"}],
            "user_input": "hello",
            "diagnostics": {},
        }
    ]

    def _boom(*_a, **_k):
        raise RuntimeError("analyst provider down")

    monkeypatch.setattr("engine.analyst.pipeline.execute_analyst_pipeline", _boom)
    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _boom)

    def _fail_routing(*_a, **_k):
        raise RuntimeError("analyst provider down")

    monkeypatch.setattr("engine.llm_router.make_analyst_ask_fns", _fail_routing)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "x",
            "memory_session_id": live["memory_session_id"],
            "active_draft_index": 0,
        },
        context_snapshot=copy.deepcopy({k: v for k, v in live.items() if k != "state_manager"}),
        turn_no=TURN,
    )
    threads[0]()

    assert _attr_rows(sid, TURN) > 0
    failures = pr.persist_failures_for(live, turn=TURN)
    assert failures and failures[-1]["stage"] == "deferred_analyst"


def test_autosave_failure_is_recorded_and_scoped_to_session(mem, monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    GAME_SESSION["context"] = {"turn_count": 2, "memory_session_id": "save-fail"}
    GAME_SESSION["turn_log"] = []

    def _disk_full(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(pr, "save_session", _disk_full)

    assert pr.autosave_game_session_turn_log() is None
    failures = pr.persist_failures_for(GAME_SESSION["context"], turn=2)
    assert [f["stage"] for f in failures] == ["autosave"]
    assert "disk full" in failures[0]["error"]
    assert pr.persist_failures_for({"memory_session_id": "other"}) == []

    payload = pr.attach_persist_failures({"diagnostics": {}}, 2)
    assert payload["diagnostics"]["persist_failures"][0]["stage"] == "autosave"


@pytest.mark.parametrize("stream", [False, True])
def test_failed_regenerate_keeps_the_old_user_line(mem, monkeypatch, stream):
    from api.routers.play import TurnRegenerateRequest, regenerate_turn
    from api.state import GAME_SESSION

    _seed_regen_session(monkeypatch)
    monkeypatch.setattr("api.routers.play.require_inference_backend", lambda: None)
    seen = []

    class _Pipeline(_PostSyncFailPipeline):
        def __init__(self, user_input, *args, **kwargs):
            seen.append(user_input)
            super().__init__(user_input, *args, **kwargs)

    monkeypatch.setattr("engine.pipeline.TurnPipeline", _Pipeline)

    async def _go():
        resp = await regenerate_turn(TurnRegenerateRequest(user_input="Where is Ren?", stream=stream))
        return [c async for c in resp.body_iterator]

    if stream:
        asyncio.run(_go())
    else:
        with pytest.raises(HTTPException):
            asyncio.run(_go())

    latest = GAME_SESSION["turn_log"][-1]
    assert seen == ["Where is Ren?"]
    assert latest["user_input"] == "Where is Mira?"
    assert latest["_runtime"]["user_input"] == "Where is Mira?"
    assert GAME_SESSION["latest_turn_runtime"]["user_input"] == "Where is Mira?"


def test_regenerate_with_an_edited_line_stores_it(mem, monkeypatch):
    from api.routers.play import TurnRegenerateRequest, _regenerate_turn_locked
    from api.state import GAME_SESSION

    _seed_regen_session(monkeypatch)
    monkeypatch.setattr("engine.pipeline.TurnPipeline", _RegenPipeline)

    payload = asyncio.run(_regenerate_turn_locked(TurnRegenerateRequest(user_input="Where is Ren?")))

    assert payload["user_input"] == "Where is Ren?"
    assert GAME_SESSION["turn_log"][-1]["user_input"] == "Where is Ren?"
    assert GAME_SESSION["latest_turn_runtime"]["user_input"] == "Where is Ren?"


async def _post_then_hang_up(path: str, body: dict, started: asyncio.Event) -> None:
    """One raw ASGI request whose client leaves once the pipeline is running."""
    import json

    from api.app import create_app

    # The real middleware stack: it changes how a disconnect reaches the handler.
    app = create_app()
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(_message):
        return None

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "root_path": "",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
    }
    await app(scope, receive, send)


@pytest.mark.parametrize("path", ["/api/turn", "/api/turn/regenerate"])
def test_stop_without_streaming_does_not_commit(mem, monkeypatch, path):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, acquire_session_mutation, release_session_mutation

    _seed_regen_session(monkeypatch)
    monkeypatch.setattr("api.routers.play.require_inference_backend", lambda: None)
    monkeypatch.setattr(pr, "save_session", lambda *_a, **_k: "save-boundary")
    before = copy.deepcopy(GAME_SESSION["turn_log"][-1]["drafts"])

    async def _go():
        started = asyncio.Event()

        class _SlowPipeline(_RegenPipeline):
            async def run(self):
                started.set()
                await asyncio.sleep(2)
                return await super().run()

        monkeypatch.setattr("engine.pipeline.TurnPipeline", _SlowPipeline)
        await _post_then_hang_up(path, {"user_input": "I wait", "stream": False}, started)

    asyncio.run(_go())

    assert len(GAME_SESSION["turn_log"]) == 1
    assert GAME_SESSION["turn_log"][-1]["drafts"] == before
    assert GAME_SESSION["turn_log"][-1]["user_input"] == "Where is Mira?"
    acquire_session_mutation("the next turn")
    release_session_mutation()
