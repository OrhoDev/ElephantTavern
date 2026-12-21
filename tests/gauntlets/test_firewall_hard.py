"""Offline firewall gauntlets: authored secrets, rewind vs deferred analyst, idempotency."""

from __future__ import annotations

import json

import pytest

from api.init_runtime import sanitize_characters_for_client
from api.state import (
    GAME_SESSION,
    bump_analyst_generation,
    recall_completed_request,
    remember_completed_request,
)
from engine.context import build_prompt
from engine.memory.identity import ensure_memory_event_id
from engine.memory.retrieval import retrieve_memory_context
from engine.memory_store import log_event
from engine.secrets import narrator_secret_lines

from tests.helpers.deferred_llm import patch_deferred_llm_stubs as _patch_deferred_llm_stubs
from tests.gauntlets.conftest import (
    ashfall_mini_context,
    char_by,
    count_turn_events,
    offline_embeddings,
    player_jordan,
    rook,
    run_turn,
    mira_mini_context,
    stub_semantic_ranks,
    wrap_narration,
)

pytestmark = pytest.mark.gauntlet

SECRET_BODY = "GAUNTLET_REN_BASS_STASH_ZX9"


class _CapturingThread:
    def __init__(self, sink):
        self._sink = sink

    def __call__(self, target=None, daemon=None, **_kwargs):
        self._sink.append(target)
        return type("_Handle", (), {"start": lambda _self: None})()


def test_authored_secret_body_never_enters_retrieval_prompt_or_client(fresh_db):
    ctx = mira_mini_context()
    sm = ctx["state_manager"]
    sm.secrets = [
        {
            "id": "kitchen-stash",
            "body": SECRET_BODY,
            "audiences": ["Ren Carver"],
        }
    ]
    ren = char_by(ctx, "ren_carver")
    ren["secrets"] = list(sm.secrets)
    sid = ensure_memory_event_id(ctx)
    log_event(
        sid,
        2,
        "turn",
        "Ren Carver bought river-mint tea and sat in the stall back room.",
        witnesses=["Ren Carver", "Jordan Reed"],
    )

    with offline_embeddings(), stub_semantic_ranks([]):
        hits = retrieve_memory_context(
            "Ren kitchen river-mint tea",
            session_id=sid,
            include_graph=False,
            total_limit=8,
            limit_per_source=8,
            scene_names=["Ren Carver", "Jordan Reed"],
            current_turn=6,
        )
        prompt = build_prompt(ctx, "What is Ren hiding in the kitchen?")
        guarded = narrator_secret_lines(ctx)

    hit_blob = " ".join(str(h.get("content") or "") for h in hits)
    assert SECRET_BODY not in hit_blob
    assert SECRET_BODY not in prompt
    assert SECRET_BODY not in (guarded or "")
    client = sanitize_characters_for_client(
        ctx.get("characters") or [],
        "standalone",
        user_character="jordan",
        play_context=ctx,
    )
    dumped = json.dumps(client)
    assert SECRET_BODY not in dumped
    assert all("secrets" not in row for row in client if isinstance(row, dict))
    assert not any(
        SECRET_BODY in str((row.get("visible_secrets") or ""))
        for row in client
        if isinstance(row, dict)
    )


def test_deferred_analyst_rewind_composes_identity_tokens_and_skips_ese(monkeypatch):
    """Rewind changes turn_count, generation, nonce, and draft; worker must not merge."""
    import api.play_runtime as pr
    from api.state import mark_analyst_idle

    mark_analyst_idle()
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    live_ctx = {
        "turn_count": 10,
        "memory_session_id": "sess-gauntlet-rewind",
        "characters": [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 100}}}],
        "scene": "Hall",
        "_regen_nonce": "nonce-10",
        "_analyst_generation": 0,
    }
    GAME_SESSION["context"] = live_ctx
    GAME_SESSION["session_id"] = "save-gauntlet-rewind"
    GAME_SESSION["turn_log"] = [{"turn": 10, "active_draft_index": 0, "diagnostics": {}}]
    GAME_SESSION["analyst_generation"] = 0

    merged = []
    persisted = []
    checkpointed = []
    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: checkpointed.append(ctx))
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-gauntlet-rewind")
    monkeypatch.setattr(
        "engine.roster_merge.merge_character_roster_from_snapshot",
        lambda *a, **k: merged.append(True) or True,
    )
    monkeypatch.setattr(
        "engine.ese_apply.persist_applied_ese_ops",
        lambda *a, **k: persisted.append(True),
    )
    monkeypatch.setattr(
        "engine.analyst.execute_analyst_pipeline",
        lambda *a, **k: {
            "extractions": [],
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "vitals_delta",
                        "entity": "A",
                        "impact_severity": "major",
                        "committed": True,
                    }
                ]
            },
            "vitals_applied": {"a": ["hp"]},
        },
    )
    _patch_deferred_llm_stubs(monkeypatch)
    threads = []
    monkeypatch.setattr(pr.threading, "Thread", _CapturingThread(threads))
    snap = dict(live_ctx)
    snap["characters"] = [{"name": "A", "character_id": "a", "state": {"stats": {"hp": 10}}}]
    pr.launch_deferred_analyst(
        deferred_payload={
            "message": "x",
            "memory_session_id": "sess-gauntlet-rewind",
            "active_draft_index": 0,
        },
        context_snapshot=snap,
        turn_no=10,
    )

    live_ctx["turn_count"] = 3
    live_ctx["_regen_nonce"] = "nonce-rewound"
    GAME_SESSION["turn_log"] = [{"turn": 3, "active_draft_index": 1, "diagnostics": {}}]
    bump_analyst_generation()
    threads[0]()

    assert merged == []
    assert persisted == []
    assert checkpointed == []
    assert live_ctx["characters"][0]["state"]["stats"]["hp"] == 100
    assert live_ctx["turn_count"] == 3

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_turn_idempotency_same_request_id_does_not_double_charge_or_write(fresh_db):
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["_completed_requests"] = None

    ctx = ashfall_mini_context(
        characters=[player_jordan(), rook()],
        memory=True,
        techniques=True,
        encounters=False,
        analyst=False,
    )
    ensure_memory_event_id(ctx)
    sid = int(ctx["memory_event_id"])
    jordan = char_by(ctx, "jordan")
    start_energy = int(jordan["state"]["stats"]["energy"])
    request_id = "gauntlet-beat-ember-1"

    def _once(user_input: str, narration: str):
        cached = recall_completed_request(request_id)
        if cached is not None:
            return cached, True
        extras = {}
        result = run_turn(
            ctx,
            user_input,
            wrap_narration(narration, mood="combat"),
            play=True,
            extras=extras,
        )
        if "error" not in result:
            remember_completed_request(request_id, result)
        return result, False

    first, replayed_first = _once("/use Ember Lance", "Jordan fires Ember Lance.")
    assert replayed_first is False
    assert "error" not in first
    jordan = char_by(ctx, "jordan")
    energy_after = int(jordan["state"]["stats"]["energy"])
    assert energy_after == start_energy - 15
    events_after_first = count_turn_events(sid)

    second, replayed_second = _once("/use Ember Lance", "Jordan fires Ember Lance again.")
    assert replayed_second is True
    assert second is first
    jordan = char_by(ctx, "jordan")
    assert int(jordan["state"]["stats"]["energy"]) == energy_after
    assert count_turn_events(sid) == events_after_first
    cds = jordan["state"].get("cooldowns") or {}
    assert int(cds.get("ember-lance") or 0) == 1

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)
