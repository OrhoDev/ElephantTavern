"""Same-turn regen drafts must replace analyst SQLite state, not stack it."""

from __future__ import annotations

import copy

import pytest

from engine.memory_store import ensure_schema
from engine.memory.schema import _connect


class _CapturingThread:
    def __init__(self, bucket):
        self._bucket = bucket

    def __call__(self, target=None, daemon=None, args=(), kwargs=None):
        kwargs = kwargs or {}

        class _T:
            def start(inner_self):
                self._bucket.append(lambda: target(*args, **kwargs) if target else None)

        return _T()


@pytest.fixture()
def isolated_mem(tmp_path, monkeypatch):
    db_path = tmp_path / "engine.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    return db_path


def _live_ctx(turn: int = 3):
    return {
        "turn_count": turn,
        "memory_session_id": "regen-iso",
        "memory_mode": "event_sourced",
        "world": "test",
        "world_id": "test",
        "characters": [
            {
                "name": "Kim Pine",
                "character_id": "kim_pine",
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
        "user_character": "Jack Doyle",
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
    create_entity("Kim Pine", "character", world_id="test")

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
                "user_input": "Where is Scott?",
                "pre_context": copy.deepcopy(live),
                "draft_contexts": [copy.deepcopy(live), copy.deepcopy(live)],
            },
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = GAME_SESSION["turn_log"][0]["_runtime"]

    from engine.memory_store import get_entity_id_by_name

    kim_eid = get_entity_id_by_name("Kim Pine", world_id="test")

    def _analyst_a(*_a, **_k):
        return {
            "status": "success",
            "extractions": [
                {
                    "type": "attribute",
                    "entity": "Kim Pine",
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
                        "entity": "Kim Pine",
                        "attribute": "status.mood",
                        "new_value": "annoyed",
                        "committed": True,
                        "_entity_id": kim_eid,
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
                    "entity": "Kim Pine",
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
                        "entity": "Kim Pine",
                        "attribute": "status.mood",
                        "new_value": "happy",
                        "committed": True,
                        "_entity_id": kim_eid,
                    },
                ],
                "vitals_applied": {},
            },
        }

    monkeypatch.setattr(pr, "write_turn_checkpoint", lambda ctx: None)
    monkeypatch.setattr(pr, "autosave_game_session_turn_log", lambda: "save-regen")
    monkeypatch.setattr(pr, "merge_character_roster_from_snapshot", lambda *a, **k: True)
    monkeypatch.setattr(
        "engine.ese_apply.apply_ghost_commands_after_analyst",
        lambda commands, ctx, vitals: ([], vitals),
    )

    threads = []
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


def test_draft_without_player_location_is_not_a_scene_commit():
    import api.play_runtime as pr

    live = {
        "scene": "Burger joint",
        "user_character": "Jack Doyle",
        "characters": [
            {"name": "Jack Doyle", "is_player": True, "character_id": "jack"},
        ],
    }
    assert not pr._draft_committed_player_location({"ese_ledger": {"applied_ops": []}}, live)
    assert pr._draft_committed_player_location(
        {
            "ese_ledger": {
                "applied_ops": [
                    {
                        "type": "attribute",
                        "entity": "Jack Doyle",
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
    create_entity("Kim Pine", "character", world_id="test")
    eid = get_entity_id_by_name("Kim Pine", world_id="test")

    assert pr.replace_turn_analyst_ledger(
        live_ctx=live,
        ese_ledger={
            "applied_ops": [
                {
                    "type": "attribute",
                    "entity": "Kim Pine",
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
                    "entity": "Kim Pine",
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
