"""
Regressions for persistence, identity, prompt-budget, and session-mutation invariants.

Each test fails on the pre-fix code and describes the invariant, not the implementation.
"""

import pytest

from tests.helpers.deferred_llm import patch_deferred_llm_stubs as _patch_deferred_llm_stubs

from engine.hard_rules import UNVERIFIED_VERDICT, parse_referee_verdict
from engine.llm_router.capabilities import (
    StructuredOutputTier,
    tier_supports_incremental_stream,
    weakest_tier,
)
from engine.memory_store import (
    coerce_scoped_session_id,
    get_entity_id_by_name,
    normalize_memory_event_id,
)


# D5 - an unusable referee response must not read as a pass.


@pytest.mark.parametrize("raw", ["", "   ", "\n"])
def test_empty_referee_response_is_not_a_pass(raw):
    verdict, violation = parse_referee_verdict(raw)
    assert verdict == UNVERIFIED_VERDICT
    assert violation is None


@pytest.mark.parametrize(
    "raw",
    [
        "API Error: No GROQ_API_KEY configured.",
        "[All providers failed for task 'referee']",
        "[Routing error: unknown task 'referee']",
    ],
)
def test_router_failure_is_not_a_referee_pass(raw):
    verdict, _ = parse_referee_verdict(raw)
    assert verdict == UNVERIFIED_VERDICT


def test_referee_still_parses_real_verdicts():
    assert parse_referee_verdict("VALID")[0] == "VALID"

    verdict, violation = parse_referee_verdict(
        'INVALID_RULE\nRULE: No flight\nMESSAGE: You cannot fly here.'
    )
    assert verdict == "INVALID_RULE"
    assert violation["rule"] == "No flight"
    assert violation["message"] == "You cannot fly here."

    assert parse_referee_verdict("INVALID_MECHANIC\nREASON: Out of energy.")[0] == (
        "INVALID: Out of energy."
    )


def test_garbage_referee_prose_is_unverified():
    assert parse_referee_verdict("Looks fine to me")[0] == UNVERIFIED_VERDICT
    assert parse_referee_verdict("The action succeeds.")[0] == UNVERIFIED_VERDICT


def test_unverified_referee_blocks_only_when_hard_rules_are_active():
    from engine.pipeline import TurnPipeline

    pipeline = TurnPipeline.__new__(TurnPipeline)
    pipeline.tc = type("TC", (), {"diagnostics": {}})()

    verdict, violation = pipeline._resolve_unverified_referee("")
    assert verdict == "VALID"
    assert violation is None
    assert pipeline.tc.diagnostics["referee_unverified"] is True

    verdict, violation = pipeline._resolve_unverified_referee("RULE: No flight")
    assert verdict == UNVERIFIED_VERDICT
    assert violation["blocked"] is True
    assert violation["reason"] == "referee_unavailable"


# D3 - scoped state writes must use the integer session id, never the raw string.


def test_string_session_reference_normalizes_to_scoped_integer():
    raw = "sess-abc-123"
    assert coerce_scoped_session_id(raw) == normalize_memory_event_id(raw)


def test_absent_session_reference_stays_unscoped():
    # normalize_memory_event_id collapses these to 1; an absent scope must stay absent
    # rather than silently attaching writes to session 1.
    for empty in (None, "", "   ", 0):
        assert coerce_scoped_session_id(empty) is None


def test_push_state_to_db_scopes_string_session_ids():
    """
    attributes.session_id is the integer memory-event id. Writing the raw string there
    puts the row in a scope nothing else queries, so the state is effectively lost.
    """
    from engine.memory_store import _connect, create_entity, push_state_to_db

    create_entity("Scoped Hero", "character", world_id="test")
    eid = get_entity_id_by_name("Scoped Hero", world_id="test")
    raw_session = "sess-scoped-write"

    push_state_to_db(
        {"name": "Scoped Hero", "state": {"stats": {"hp": 42}}},
        session_id=raw_session,
        turn_number=3,
        world_id="test",
    )

    conn = _connect()
    try:
        row = conn.execute(
            "SELECT session_id FROM attributes WHERE entity_id = ? AND key = 'vitals.hp'",
            (eid,),
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert row["session_id"] == normalize_memory_event_id(raw_session)


def test_push_state_to_db_leaves_unscoped_writes_unscoped():
    from engine.memory_store import _connect, create_entity, push_state_to_db

    create_entity("Unscoped Hero", "character", world_id="test")
    eid = get_entity_id_by_name("Unscoped Hero", world_id="test")

    push_state_to_db({"name": "Unscoped Hero", "state": {"stats": {"hp": 7}}}, world_id="test")

    conn = _connect()
    try:
        row = conn.execute(
            "SELECT session_id FROM attributes WHERE entity_id = ? AND key = 'vitals.hp'",
            (eid,),
        ).fetchone()
    finally:
        conn.close()

    assert row["session_id"] is None


# D7 - a streaming call's structured-output guarantee is the weakest provider it can reach.


def test_chain_guarantee_is_the_weakest_reachable_provider():
    assert (
        weakest_tier(
            [
                StructuredOutputTier.JSON_SCHEMA_STRICT,
                StructuredOutputTier.FORCED_TOOL_CALL,
            ]
        )
        is StructuredOutputTier.FORCED_TOOL_CALL
    )
    assert weakest_tier([]) is StructuredOutputTier.PROMPT_ONLY


@pytest.fixture()
def mem_db_ctx():
    """Event-sourced context on the autouse temp database."""
    from engine.memory_store import ensure_memory_event_id

    ctx = {
        "memory_session_id": "sess-retention",
        "memory_mode": "event_sourced",
        "turn_count": 0,
        "characters": [{"name": "Hero", "state": {"stats": {"hp": 100}}}],
        "scene": "test",
        "combat_active": False,
        "chrono": {},
        "global_inventory": [],
        "world_state": "",
        "event_log": [],
    }
    return ctx, ensure_memory_event_id(ctx)


class _Assignment:
    def __init__(self, provider, model):
        self.provider = provider
        self.model = model


class _Chain:
    def __init__(self, *pairs):
        self.assignments = [_Assignment(p, m) for p, m in pairs]


@pytest.fixture()
def all_providers_reachable(monkeypatch):
    """Capability, not local credentials, is what these tests are about."""
    monkeypatch.setattr("engine.llm_router._provider_available", lambda *_a, **_k: True)


def test_groq_primary_with_anthropic_fallback_streams_incrementally_when_both_reachable(
    all_providers_reachable,
):
    from engine.llm_router.structured_output import _reachable_tier

    chain = _Chain(
        ("groq", "llama-3.3-70b-versatile"),
        ("anthropic", "claude-3-5-haiku-latest"),
    )
    tier = _reachable_tier(chain, None, None, {})
    assert tier_supports_incremental_stream(tier), (
        "Anthropic tool streams forward schema via input_json deltas; mixed chains may "
        "use the incremental structured narrator path when every reachable hop supports it."
    )


def test_all_json_capable_chain_still_streams_incrementally(all_providers_reachable):
    from engine.llm_router.structured_output import _reachable_tier

    chain = _Chain(("groq", "llama-3.3-70b-versatile"), ("openai", "gpt-4o-mini"))
    assert tier_supports_incremental_stream(_reachable_tier(chain, None, None, {}))


def test_unreachable_fallbacks_do_not_downgrade_the_guarantee(monkeypatch):
    from engine.llm_router.structured_output import _reachable_tier

    monkeypatch.setattr(
        "engine.llm_router._provider_available",
        lambda provider, *_a, **_k: provider == "groq",
    )
    chain = _Chain(
        ("groq", "llama-3.3-70b-versatile"),
        ("anthropic", "claude-3-5-haiku-latest"),
    )
    assert tier_supports_incremental_stream(_reachable_tier(chain, None, None, {}))


# D6 - providers on the incremental path must actually receive the schema.


@pytest.mark.parametrize(
    "module_name, builder",
    [
        ("engine.engine_local", "ollama_format_payload"),
        ("engine.engine_openai_compat", "_apply_compat_response_format"),
        ("engine.engine_anthropic", "pop_json_schema_kwargs"),
    ],
)
def test_streaming_providers_forward_the_json_schema(module_name, builder):
    import inspect
    import importlib

    source = inspect.getsource(importlib.import_module(module_name).ask_stream)
    assert "pop_json_schema_kwargs" in source and builder in source, (
        f"{module_name}.ask_stream is on the incremental structured-output path but "
        "never applies the caller's schema."
    )


# D1 - a checkpoint must not be published before the turn's last writer commits.


@pytest.fixture()
def stub_play_session(monkeypatch):
    """Minimal live session so persist_turn_from_data can run without a real world."""
    import api.play_runtime as pr
    from api.state import GAME_SESSION

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = {"turn_count": 5, "memory_session_id": "sess-cp"}
    GAME_SESSION["turn_log"] = []

    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-1")
    monkeypatch.setattr(pr, "enrich_turn_payload", lambda payload, sid=None: payload)

    yield pr

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def _turn_data(*, deferred: bool):
    diagnostics = {"command_mode": not deferred}
    if deferred:
        diagnostics["_deferred_analyst_payload"] = {"message": "something happened"}
    return {"scene": "a room", "panels": [], "diagnostics": diagnostics}


def test_checkpoint_is_deferred_when_the_analyst_still_has_writes(
    stub_play_session, monkeypatch
):
    """
    Replay skips the ledger at or below the checkpoint turn. Checkpointing before the
    deferred analyst commits therefore drops the analyst's writes permanently.
    """
    from api.state import GAME_SESSION

    pr = stub_play_session
    calls = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: calls.append("checkpoint"))
    monkeypatch.setattr(pr, "launch_deferred_analyst", lambda **kw: calls.append("analyst"))

    pr.persist_turn_from_data("look around", _turn_data(deferred=True), {})

    assert calls == ["analyst"], (
        "the checkpoint must be written by the analyst once it commits, not inline"
    )
    assert GAME_SESSION["turn_log"][-1]["durable_save"] is True


def test_failed_turn_save_marks_the_beat_unsaved(stub_play_session, monkeypatch):
    from api.state import GAME_SESSION

    pr = stub_play_session
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: None)
    monkeypatch.setattr(pr, "launch_deferred_analyst", lambda **kw: None)
    pr.persist_turn_from_data("look around", _turn_data(deferred=True), {})
    assert GAME_SESSION["turn_log"][-1]["durable_save"] is False


def test_checkpoint_is_written_inline_when_nothing_is_deferred(
    stub_play_session, monkeypatch
):
    pr = stub_play_session
    calls = []
    monkeypatch.setattr(
        pr,
        "write_mechanical_command_checkpoint",
        lambda ctx: calls.append("checkpoint"),
    )
    monkeypatch.setattr(pr, "launch_deferred_analyst", lambda **kw: calls.append("analyst"))

    pr.persist_turn_from_data("look around", _turn_data(deferred=False), {})

    assert calls == ["checkpoint"]


def test_canon_slash_invalidates_inflight_analyst(stub_play_session, monkeypatch):
    pr = stub_play_session
    from api.state import GAME_SESSION

    monkeypatch.setattr(pr, "write_mechanical_command_checkpoint", lambda ctx: True)

    GAME_SESSION["analyst_generation"] = 4
    GAME_SESSION["context"]["_canon_override_applied"] = True
    turn = _turn_data(deferred=False)
    turn["diagnostics"]["command_input"] = '/mood "Kesh" annoyed'

    pr.persist_turn_from_data('/mood "Kesh" annoyed', turn, {})

    assert "_canon_override_applied" not in GAME_SESSION["context"]
    assert GAME_SESSION["analyst_generation"] == 5


def test_deferred_analyst_checkpoints_after_it_commits(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {"turn_count": 5, "memory_session_id": "sess-cp", "characters": []}
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = [{"turn": 5, "active_draft_index": 0}]

    checkpointed = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: checkpointed.append(ctx))
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-1")
    monkeypatch.setattr(
        "engine.roster_merge.merge_character_roster_from_snapshot",
        lambda *a, **k: False,
    )
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda c: 1)
    monkeypatch.setattr("engine.memory.replay.purge_session_memory_at_turn", lambda *a, **k: None)
    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline", lambda *a, **k: {"extractions": []}
    )
    _patch_deferred_llm_stubs(monkeypatch)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))

    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "sess-cp"},
        context_snapshot=dict(live_ctx),
        turn_no=5,
    )
    assert len(threads) == 1
    threads[0]()

    assert checkpointed == [live_ctx]

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_deferred_analyst_does_not_checkpoint_into_a_swapped_session(monkeypatch):
    """A session load or rewind mid-analyst must not have this turn's checkpoint applied."""
    import api.play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = {"turn_count": 5, "memory_session_id": "sess-cp", "characters": []}
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = []

    checkpointed = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: checkpointed.append(ctx))
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-2")

    def _swap_session(*a, **k):
        GAME_SESSION["session_id"] = "save-2"
        GAME_SESSION["context"] = {"memory_session_id": "sess-other", "characters": []}
        return {"extractions": []}

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", _swap_session)
    _patch_deferred_llm_stubs(monkeypatch)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))

    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "sess-cp"},
        context_snapshot={"memory_session_id": "sess-cp", "characters": []},
        turn_no=5,
    )
    threads[0]()

    assert checkpointed == []

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_deferred_analyst_aborts_before_pipeline_if_session_already_swapped(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = {"turn_count": 5, "memory_session_id": "sess-other", "characters": []}
    GAME_SESSION["session_id"] = "save-2"
    GAME_SESSION["turn_log"] = []

    called = []
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: called.append("pipeline") or {"extractions": []},
    )
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: called.append("checkpoint"))
    _patch_deferred_llm_stubs(monkeypatch)

    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))

    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "sess-cp"},
        context_snapshot={"memory_session_id": "sess-cp", "characters": []},
        turn_no=5,
    )
    threads[0]()

    assert called == []

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_deferred_analyst_does_not_commit_after_rewind_in_place(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {
        "turn_count": 10,
        "memory_session_id": "sess-cp",
        "characters": [{"name": "A", "state": {"stats": {"hp": 100}}}],
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = []
    GAME_SESSION["analyst_generation"] = 0

    merged = []
    checkpointed = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: checkpointed.append(ctx))
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-1")
    monkeypatch.setattr(
        "engine.roster_merge.merge_character_roster_from_snapshot",
        lambda *a, **k: merged.append(True) or True,
    )
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: {"extractions": [], "ese_ledger": {"applied_ops": []}},
    )
    _patch_deferred_llm_stubs(monkeypatch)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "A", "state": {"stats": {"hp": 10}}}]
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "sess-cp"},
        context_snapshot=snap,
        turn_no=10,
    )

    live_ctx["turn_count"] = 3
    threads[0]()

    assert merged == []
    assert checkpointed == []

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_deferred_analyst_does_not_commit_after_regen_nonce_changes(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, bump_analyst_generation, mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {
        "turn_count": 5,
        "memory_session_id": "sess-cp",
        "characters": [],
        "_regen_nonce": "old-1",
    }
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "Guild Officer Kesh", "state": {"stats": {}}}]
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "active_draft_index": 0,
            "drafts": [{"panels": []}, {"panels": []}],
            "_runtime": {"draft_contexts": [dict(live_ctx), dict(live_ctx)]},
        }
    ]
    GAME_SESSION["analyst_generation"] = 0

    checkpointed = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: checkpointed.append(ctx))
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-1")
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: {"extractions": [], "status": "success"},
    )
    _patch_deferred_llm_stubs(monkeypatch)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "x",
            "memory_session_id": "sess-cp",
            "active_draft_index": 0,
        },
        context_snapshot=snap,
        turn_no=5,
    )
    bump_analyst_generation()
    live_ctx["_regen_nonce"] = "new-2"
    GAME_SESSION["turn_log"][-1]["active_draft_index"] = 1
    threads[0]()

    assert checkpointed == []
    runtime = GAME_SESSION["turn_log"][-1]["_runtime"]
    slot_chars = runtime["draft_contexts"][0].get("characters") or []
    assert any(str(c.get("name") or "") == "Guild Officer Kesh" for c in slot_chars)
    assert live_ctx.get("characters") == []

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_deferred_analyst_skips_when_a_later_turn_already_landed(monkeypatch):
    import api.play_runtime as pr
    from api.state import GAME_SESSION, mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {"turn_count": 5, "memory_session_id": "sess-cp", "characters": []}
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-1"
    GAME_SESSION["turn_log"] = []
    GAME_SESSION["analyst_generation"] = 0

    checkpointed = []
    extracted = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: checkpointed.append(ctx))
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: extracted.append("ran") or {"extractions": []},
    )
    _patch_deferred_llm_stubs(monkeypatch)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    pr.launch_deferred_analyst(
        deferred_payload={"message": "x", "memory_session_id": "sess-cp"},
        context_snapshot=dict(live_ctx),
        turn_no=5,
    )
    live_ctx["turn_count"] = 6
    threads[0]()

    assert extracted == []
    assert checkpointed == []

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


class _CapturingThread:
    """Replaces threading.Thread so the worker runs synchronously and deterministically."""

    def __init__(self, sink):
        self._sink = sink

    def __call__(self, target=None, daemon=None, **_kwargs):
        self._sink.append(target)
        return type("_Handle", (), {"start": lambda _self: None})()


# D8/D9 - one session mutation at a time, and a retried turn is not a second turn.


def test_second_concurrent_mutation_is_rejected():
    from api.state import SessionBusyError, session_mutation

    with session_mutation("a turn"):
        with pytest.raises(SessionBusyError):
            with session_mutation("another turn"):
                pass

    # Guard is released after the first mutation completes.
    with session_mutation("a later turn"):
        pass


def test_guard_is_released_when_a_mutation_raises():
    from api.state import SessionBusyError, session_mutation

    with pytest.raises(ValueError):
        with session_mutation("a failing turn"):
            raise ValueError("pipeline blew up")

    with session_mutation("the next turn"):
        pass


def test_timeline_lock_returns_409_while_a_turn_is_in_flight():
    from fastapi import HTTPException

    from api.routers.session import _http_session_lock
    from api.state import session_mutation

    @_http_session_lock("session rewind")
    def rewind():
        return "ok"

    with session_mutation("a turn"):
        with pytest.raises(HTTPException) as ei:
            rewind()
        assert ei.value.status_code == 409
        assert "a turn" in str(ei.value.detail)


def test_timeline_lock_bumps_analyst_generation_on_success():
    from api.routers.session import _http_session_lock
    from api.state import GAME_SESSION, current_analyst_generation

    saved_gen = GAME_SESSION.get("analyst_generation")
    GAME_SESSION["analyst_generation"] = 3
    GAME_SESSION["context"] = {"turn_count": 2}

    @_http_session_lock("session rewind")
    def rewind():
        return "ok"

    assert rewind() == "ok"
    assert current_analyst_generation() == 4
    assert GAME_SESSION["context"]["_analyst_generation"] == 4

    if saved_gen is None:
        GAME_SESSION.pop("analyst_generation", None)
    else:
        GAME_SESSION["analyst_generation"] = saved_gen


def test_branch_reload_does_not_take_a_nested_session_lock():
    from fastapi import HTTPException

    from api.routers.session import LoadRequest, _load_game_unlocked
    from api.state import session_mutation

    with session_mutation("session branch"):
        with pytest.raises(HTTPException) as ei:
            _load_game_unlocked(LoadRequest(session_id="missing-session"))
        assert ei.value.status_code == 404


def test_completed_turn_is_recalled_instead_of_reapplied():
    from api.state import (
        GAME_SESSION,
        recall_completed_request,
        remember_completed_request,
    )

    GAME_SESSION.pop("_completed_requests", None)
    payload = {"turn": 4, "narration_text": "the door opens"}

    assert recall_completed_request("req-1") is None
    remember_completed_request("req-1", payload)
    assert recall_completed_request("req-1") == payload

    # An absent request id must never collide with another retry.
    assert recall_completed_request("") is None
    remember_completed_request("", {"turn": 99})
    assert recall_completed_request("") is None
    GAME_SESSION.pop("_completed_requests", None)


# D2 - the ledger omits deterministic mechanics, so checkpoints carry recent fidelity.


def test_checkpoints_are_dense_by_default():
    from engine.memory.replay import DEFAULT_CHECKPOINT_INTERVAL

    assert DEFAULT_CHECKPOINT_INTERVAL == 1


def test_legacy_sparse_interval_is_upgraded_not_migrated(monkeypatch):
    """Existing engine.db rows hold 50; they must not hold a session at 50 turns."""
    import engine.memory.replay as mr

    monkeypatch.setattr(
        mr, "_ensure_session_memory_stats", lambda conn, eid: {"load_count": 0, "checkpoint_interval": 50}
    )
    assert mr.get_checkpoint_interval(1) == 1


def test_retention_keeps_recent_turns_exactly():
    from engine.memory.replay import DENSE_RETENTION_TURNS, checkpoint_turns_to_keep

    turns = list(range(1, 401))
    keep = checkpoint_turns_to_keep(turns)

    for turn in range(400 - DENSE_RETENTION_TURNS + 1, 401):
        assert turn in keep, f"turn {turn} is inside the dense window and must be kept"


def test_retention_thins_history_and_keeps_an_anchor():
    from engine.memory.replay import (
        MEDIUM_RETENTION_STRIDE,
        SPARSE_RETENTION_STRIDE,
        checkpoint_turns_to_keep,
    )

    turns = list(range(1, 401))
    keep = checkpoint_turns_to_keep(turns)

    assert len(keep) < len(turns), "retention must actually thin history"
    # Oldest checkpoint is the base every replay starts from.
    assert 1 in keep
    assert 400 in keep

    medium = [t for t in keep if 150 <= t <= 340]
    assert medium and all(
        t % MEDIUM_RETENTION_STRIDE == 0 or t > 350 for t in medium
    )
    ancient = [t for t in keep if t < 140 and t != 1]
    assert all(t % SPARSE_RETENTION_STRIDE == 0 for t in ancient)


def test_retention_is_a_noop_for_short_sessions():
    from engine.memory.replay import checkpoint_turns_to_keep

    turns = list(range(1, 31))
    assert checkpoint_turns_to_keep(turns) == set(turns)


def test_prune_removes_only_unkept_checkpoints(mem_db_ctx):
    from engine.memory.replay import (
        checkpoint_turns_to_keep,
        find_checkpoint,
        prune_checkpoints,
        write_checkpoint,
    )

    ctx, session_event_id = mem_db_ctx
    for turn in range(1, 121):
        ctx["turn_count"] = turn
        write_checkpoint(ctx, turn_number=turn)

    removed = prune_checkpoints(session_event_id)
    keep = checkpoint_turns_to_keep(list(range(1, 121)))

    assert removed == 120 - len(keep)
    assert find_checkpoint(session_event_id, 120) is not None
    for turn in sorted(keep):
        cp = find_checkpoint(session_event_id, turn)
        assert cp is not None and int(cp["turn_number"]) == turn


# D4 - hard rules reach social turns; the referee runs only on relevant turns.


def test_uncompiled_rule_always_reaches_the_referee():
    """The gate may only narrow the referee's work for rules it has actually read."""
    from engine.rule_compiler import select_triggered_rules

    rules = [{"id": 1, "rule_text": "No one may fly.", "trigger_terms_json": None}]
    assert select_triggered_rules(rules, "I walk to the market") == rules


def test_compiled_rule_is_skipped_when_nothing_matches():
    import json

    from engine.rule_compiler import select_triggered_rules

    rules = [
        {
            "id": 1,
            "rule_text": "No one may fly.",
            "trigger_terms_json": json.dumps(["fly", "flying", "soar", "levitate"]),
        }
    ]
    assert select_triggered_rules(rules, "I order a drink and sit down") == []


@pytest.mark.parametrize("action", ["I soar over the wall", "she is flying away", "we FLY north"])
def test_compiled_rule_triggers_on_synonyms_and_inflections(action):
    import json

    from engine.rule_compiler import select_triggered_rules

    rules = [
        {
            "id": 1,
            "rule_text": "No one may fly.",
            "trigger_terms_json": json.dumps(["fly", "flying", "soar", "levitate"]),
        }
    ]
    assert len(select_triggered_rules(rules, action)) == 1


def test_trigger_matching_does_not_fire_on_substrings():
    import json

    from engine.rule_compiler import select_triggered_rules

    rules = [{"id": 1, "rule_text": "No fire.", "trigger_terms_json": json.dumps(["fire"])}]
    assert select_triggered_rules(rules, "I firmly refuse the offer") == []
    assert len(select_triggered_rules(rules, "I set a fire")) == 1


def test_multi_word_triggers_match_as_phrases():
    import json

    from engine.rule_compiler import select_triggered_rules

    rules = [
        {
            "id": 1,
            "rule_text": "Never speak the king's true name.",
            "trigger_terms_json": json.dumps(["true name", "king"]),
        }
    ]
    assert len(select_triggered_rules(rules, "I whisper his true name")) == 1
    assert select_triggered_rules(rules, "the name is true enough") == []


def test_editing_a_rule_invalidates_its_compiled_triggers():
    from engine.memory_store import add_rule, get_active_rules, set_rule_triggers, update_rule
    from engine.rule_compiler import rule_trigger_terms

    rid = add_rule("world", 4242, "No one may fly.")
    set_rule_triggers(rid, ["fly", "soar"], source="model")
    assert rule_trigger_terms(get_active_rules("world", 4242)[0]) == ["fly", "soar"]

    update_rule(rid, "No one may swim.")
    # Stale triggers would let the gate skip the referee for a rule that now says
    # something else, so they must be dropped rather than kept.
    assert rule_trigger_terms(get_active_rules("world", 4242)[0]) is None


def test_lexical_compile_fallback_covers_content_words():
    from engine.rule_compiler import lexical_triggers

    terms = lexical_triggers("Nobody in this city may speak the king's true name")
    assert "city" in terms and "speak" in terms and "king" in terms
    # Stopwords would match nearly every input and defeat the gate.
    assert "the" not in terms and "may" not in terms and "in" not in terms


def test_compile_falls_back_to_lexical_when_the_model_is_unreachable(monkeypatch):
    from engine import rule_compiler

    def _boom(*_a, **_k):
        raise RuntimeError("no provider")

    monkeypatch.setattr("engine.llm_router.ask_sync", _boom)
    terms, source = rule_compiler.compile_rule_text("No one may fly over the city")

    assert source == rule_compiler.COMPILE_SOURCE_LEXICAL
    assert "fly" in terms


def test_compile_keeps_the_authors_own_words_alongside_model_terms(monkeypatch):
    from engine import rule_compiler

    monkeypatch.setattr(
        "engine.llm_router.ask_sync",
        lambda *a, **k: ('{"triggers": ["soar", "levitate"]}', 0, 0, ""),
    )
    terms, source = rule_compiler.compile_rule_text("No one may fly", use_model=True)

    assert source == rule_compiler.COMPILE_SOURCE_MODEL
    assert "soar" in terms
    assert "fly" in terms, "the literal authored term is the likeliest to appear verbatim"


# D4 - deterministic checks that never needed a model.


def test_hp_recovery_clears_incapacitated_beside_another_condition():
    """Recovered HP ends defeat. A second condition must not pin Incapacitated."""
    from engine.code_referee import evaluate
    from engine.combat_state import sync_incapacitation_from_hp

    character = {
        "name": "Mira",
        "state": {
            "stats": {"hp": 40, "max_hp": 40},
            "conditions": ["Incapacitated", "Wounded"],
        },
    }
    sync_incapacitation_from_hp(character)
    assert character["state"]["stats"]["hp"] == 40
    assert character["state"]["conditions"] == ["Wounded"]
    assert evaluate({}, character) is None


def test_zero_hp_still_applies_incapacitated_beside_another_condition():
    from engine.combat_state import sync_incapacitation_from_hp

    character = {
        "name": "Mira",
        "state": {
            "stats": {"hp": 0, "max_hp": 40},
            "conditions": ["Wounded"],
        },
    }
    sync_incapacitation_from_hp(character)
    assert character["state"]["stats"]["hp"] == 0
    assert "Incapacitated" in character["state"]["conditions"]
    assert "Wounded" in character["state"]["conditions"]


def test_incapacitated_character_cannot_take_a_general_action():
    """
    The combat stage already gates techniques, but only once an action matches a known
    technique. An unconscious character sprinting across the room bypassed every gate.
    """
    from engine.code_referee import evaluate

    character = {
        "name": "Kaelen",
        "state": {"stats": {"hp": 0, "max_hp": 100}, "conditions": ["unconscious"]},
    }
    block = evaluate({}, character)
    assert block is not None
    assert block["reason"] == "incapacitated"
    assert "Kaelen" in block["message"]


def test_healthy_character_is_not_blocked():
    from engine.code_referee import evaluate

    character = {"name": "Kaelen", "state": {"stats": {"hp": 80, "max_hp": 100}}}
    assert evaluate({}, character) is None


def test_zero_hp_without_a_max_is_not_treated_as_incapacitation():
    """Entities with no vitals modelled must not be blocked by an implicit 0 HP."""
    from engine.code_referee import evaluate

    assert evaluate({}, {"name": "Narrator Prop", "state": {"stats": {}}}) is None


def test_code_referee_block_renders_a_blocked_turn():
    """The block must reach the player as a system panel, not an exception or an error."""
    from engine.code_referee import evaluate
    from engine.pipeline import TurnContextState, TurnPipeline

    character = {
        "name": "Kaelen",
        "state": {"stats": {"hp": 0, "max_hp": 100}, "conditions": ["unconscious"]},
    }
    pipeline = TurnPipeline.__new__(TurnPipeline)
    pipeline.tc = TurnContextState(
        user_input="I sprint across the room",
        context={"scene": "a room", "characters": [character], "turn_count": 3},
    )
    pipeline.tc.rule_violation = evaluate({}, character)

    result = pipeline._build_rule_blocked_turn()

    assert result["blocked"] is True
    assert result["reason"] == "incapacitated"
    assert result["narration_text"] == ""
    assert result["panels"][0]["subtype"] == "rule_block"
    assert "unconscious" in result["panels"][0]["text"]


def test_code_referee_respects_disabled_rule_validation():
    from engine.code_referee import evaluate

    character = {
        "name": "Kaelen",
        "state": {"stats": {"hp": 0, "max_hp": 100}, "conditions": ["unconscious"]},
    }
    assert evaluate({"systems": {"rules_validation": False}}, character) is None


def test_remembered_requests_stay_bounded():
    from api.state import (
        GAME_SESSION,
        _MAX_REMEMBERED_REQUESTS,
        recall_completed_request,
        remember_completed_request,
    )

    GAME_SESSION.pop("_completed_requests", None)
    total = _MAX_REMEMBERED_REQUESTS + 10
    for i in range(total):
        remember_completed_request(f"req-{i}", {"turn": i})

    assert len(GAME_SESSION["_completed_requests"]) == _MAX_REMEMBERED_REQUESTS
    assert recall_completed_request("req-0") is None
    assert recall_completed_request(f"req-{total - 1}") == {"turn": total - 1}
    GAME_SESSION.pop("_completed_requests", None)


def test_load_does_not_carry_another_sessions_groq_key(tmp_path, monkeypatch):
    from api.routers.session_load import LoadRequest, _load_game_unlocked
    from api.state import GAME_SESSION
    from engine.session_store import persist_session
    from engine.state_manager import close_state_manager

    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "sessions.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)

    world = tmp_path / "worlds" / "bleedworld"
    world.mkdir(parents=True)
    (world / "config.json").write_text("{}", encoding="utf-8")
    (world / "world.json").write_text("{}", encoding="utf-8")

    prior = "gsk-session-a"
    own = "gsk-session-b"
    persist_session({
        "metadata": {
            "session_id": "sess_b",
            "label": "B",
            "world": "bleedworld",
            "turn_count": 0,
        },
        "context": {
            "world": "bleedworld",
            "scene": "Gate",
            "user_character": "",
            "characters": [],
            "turn_count": 0,
        },
        "turn_log": [],
    })
    persist_session({
        "metadata": {
            "session_id": "sess_b_own",
            "label": "B own",
            "world": "bleedworld",
            "turn_count": 0,
        },
        "context": {
            "world": "bleedworld",
            "scene": "Gate",
            "user_character": "",
            "characters": [],
            "turn_count": 0,
            "groq_api_key_override": own,
        },
        "turn_log": [],
    })

    GAME_SESSION["groq_api_key_override"] = prior
    try:
        _load_game_unlocked(LoadRequest(session_id="sess_b"))
        ctx = GAME_SESSION.get("context") or {}
        assert "groq_api_key_override" not in ctx
        assert "groq_api_key_override" not in GAME_SESSION
        assert ctx.get("groq_api_key_override") != prior

        GAME_SESSION["groq_api_key_override"] = prior
        _load_game_unlocked(LoadRequest(session_id="sess_b_own"))
        ctx = GAME_SESSION.get("context") or {}
        assert ctx.get("groq_api_key_override") == own
        assert GAME_SESSION.get("groq_api_key_override") == own
        assert prior != own
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_init_save_failure_keeps_the_previous_session(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from api.routers.session_init import InitRequest, run_init_game
    from api.state import GAME_SESSION
    from engine.state_manager import close_state_manager

    monkeypatch.setattr("api.routers.session_init._inject_persona_bootstrap", lambda ctx, char: None)
    monkeypatch.setattr("api.routers.session_init._autosave_game_session_turn_log", lambda: None)
    monkeypatch.setattr(
        "engine.studio.library_manager.find_persona_by_id",
        lambda pid: {"character": {"name": "Jordan Reed", "background": "resident"}},
    )
    monkeypatch.setattr("engine.studio.world_authoring.ensure_standalone_world", lambda: None)
    seeded = []
    monkeypatch.setattr(
        "engine.memory.replay.seed_event_sourced_session",
        lambda *a, **k: seeded.append("seed"),
    )
    GAME_SESSION["context"] = {"scene": "Old room"}
    GAME_SESSION["session_id"] = "old-save"
    GAME_SESSION["turn_log"] = [{"turn": 1}]
    try:
        with pytest.raises(HTTPException) as raised:
            run_init_game(
                InitRequest(
                    standalone=True,
                    persona_id="jordan_reed",
                    characters=[],
                    user_character="jordan_reed",
                    scene="Apartment",
                )
            )
        assert raised.value.status_code == 500
        assert raised.value.detail == "Could not save the new session."
        assert GAME_SESSION["context"]["scene"] == "Old room"
        assert GAME_SESSION["session_id"] == "old-save"
        assert GAME_SESSION["turn_log"] == [{"turn": 1}]
        assert seeded == []
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)


def test_init_drops_previous_groq_key(tmp_path, monkeypatch):
    from api.routers.session_init import InitRequest, run_init_game
    from api.state import GAME_SESSION
    from engine.state_manager import close_state_manager

    monkeypatch.setattr("api.routers.session_init._inject_persona_bootstrap", lambda ctx, char: None)
    monkeypatch.setattr("api.routers.session_init._autosave_game_session_turn_log", lambda: "sess-init")
    monkeypatch.setattr(
        "engine.studio.library_manager.find_persona_by_id",
        lambda pid: {"character": {"name": "Jordan Reed", "background": "resident"}},
    )
    monkeypatch.setattr("engine.studio.world_authoring.ensure_standalone_world", lambda: None)
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda ctx: 1)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.context.session_persist.seed_session_roster_locations", lambda ctx: 0)
    monkeypatch.setattr("engine.memory.replay.seed_event_sourced_session", lambda *a, **k: None)

    prior = "gsk-session-a"
    GAME_SESSION["groq_api_key_override"] = prior
    try:
        run_init_game(
            InitRequest(
                standalone=True,
                persona_id="jordan_reed",
                characters=[],
                user_character="jordan_reed",
                scene="Apartment",
            )
        )
        ctx = GAME_SESSION.get("context") or {}
        assert "groq_api_key_override" not in ctx
        assert "groq_api_key_override" not in GAME_SESSION
    finally:
        ctx = GAME_SESSION.get("context")
        sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
        GAME_SESSION.clear()
        close_state_manager(sm)
