"""Branch must not share a parent sandbox or relabel the live head."""

from __future__ import annotations

import pytest


def _install_session(**values):
    from api.state import GAME_SESSION

    keys = ("context", "session_id", "turn_log", "session_label")
    saved = {key: GAME_SESSION.get(key) for key in keys}
    had = {key: key in GAME_SESSION for key in keys}
    for key in keys:
        if key in values:
            GAME_SESSION[key] = values[key]
        else:
            GAME_SESSION.pop(key, None)
    return saved, had


def _restore_session(saved, had):
    from api.state import GAME_SESSION

    for key, present in had.items():
        if present:
            GAME_SESSION[key] = saved[key]
        else:
            GAME_SESSION.pop(key, None)


def _hp(ctx):
    return ctx["characters"][0]["state"]["stats"]["hp"]


def test_branch_fails_when_dm_sandbox_copy_fails(monkeypatch):
    from fastapi import HTTPException

    from api.routers.session import TimelineTurnBody, branch_session

    parent = "dm_parentbox"
    persisted = []

    def _persist(*args, **kwargs):
        persisted.append(args)
        return "new-sid"

    monkeypatch.setattr("engine.session_store.persist_session", _persist)

    def _boom(_parent):
        raise OSError("sandbox copy failed")

    monkeypatch.setattr("engine.dm_sandbox.copy_dm_sandbox", _boom)

    saved, had = _install_session(
        context={
            "chat_mode": "character_dm",
            "sandbox_world_id": parent,
            "scene": "alley",
            "turn_count": 5,
            "characters": [{"name": "Nyx", "state": {"stats": {"hp": 40}}}],
        },
        turn_log=[
            {
                "turn": 5,
                "user_input": "look",
                "_runtime": {
                    "draft_contexts": [
                        {
                            "scene": "alley",
                            "turn_count": 5,
                            "sandbox_world_id": parent,
                            "characters": [{"name": "Nyx", "state": {"stats": {"hp": 40}}}],
                        }
                    ]
                },
            }
        ],
    )
    try:
        with pytest.raises(HTTPException) as ei:
            branch_session.__wrapped__(TimelineTurnBody(turn=5))
        assert ei.value.status_code == 500
        assert "sandbox" in str(ei.value.detail).lower()
        assert persisted == []
    finally:
        _restore_session(saved, had)


def test_branch_without_anchor_snapshot_does_not_relabel_live_head(monkeypatch):
    from fastapi import HTTPException

    from api.routers.session import TimelineTurnBody, branch_session
    from api.state import GAME_SESSION

    persisted = []
    monkeypatch.setattr(
        "engine.session_store.persist_session",
        lambda *args, **kwargs: persisted.append(args),
    )
    saved, had = _install_session(
        context={
            "scene": "throne-t30",
            "turn_count": 30,
            "characters": [{"name": "Hero", "state": {"stats": {"hp": 100}}}],
        },
        turn_log=[
            {"turn": 5, "user_input": "walk", "panels": [{"type": "narration", "text": "road"}]},
            {"turn": 30, "user_input": "sit", "panels": [{"type": "narration", "text": "throne"}]},
        ],
    )
    try:
        with pytest.raises(HTTPException) as ei:
            branch_session.__wrapped__(TimelineTurnBody(turn=5))
        assert ei.value.status_code == 400
        assert "snapshot" in str(ei.value.detail).lower()
        assert persisted == []
        live = GAME_SESSION["context"]
        assert live["turn_count"] == 30
        assert live["scene"] == "throne-t30"
        assert _hp(live) == 100
        for args in persisted:
            pkg = args[0]
            ctx = pkg.get("context") or {}
            meta = pkg.get("metadata") or {}
            assert not (int(meta.get("turn_count") or ctx.get("turn_count") or 0) == 5 and _hp(ctx) == 100)
            assert ctx.get("scene") != "throne-t30" or int(ctx.get("turn_count") or 0) != 5
    finally:
        _restore_session(saved, had)


def test_branch_without_sandbox_keeps_anchor_snapshot(monkeypatch):
    from api.routers.session import TimelineTurnBody, branch_session

    persisted = []

    def _persist(pkg, **kwargs):
        persisted.append(pkg)
        return pkg["metadata"]["session_id"]

    monkeypatch.setattr("engine.session_store.persist_session", _persist)
    monkeypatch.setattr("api.routers.session.replace_session_turn_index", lambda *a, **k: None)
    monkeypatch.setattr(
        "api.routers.session._load_game_unlocked",
        lambda req: {"session_id": req.session_id},
    )

    def _no_copy(*_a, **_k):
        raise AssertionError("a session with no sandbox must still branch")

    monkeypatch.setattr("engine.dm_sandbox.copy_dm_sandbox", _no_copy)

    saved, had = _install_session(
        context={
            "scene": "throne-t30",
            "turn_count": 30,
            "characters": [{"name": "Hero", "state": {"stats": {"hp": 100}}}],
        },
        turn_log=[
            {
                "turn": 5,
                "user_input": "walk",
                "_runtime": {
                    "draft_contexts": [
                        {
                            "scene": "road-t5",
                            "turn_count": 5,
                            "characters": [{"name": "Hero", "state": {"stats": {"hp": 9}}}],
                        }
                    ]
                },
            }
        ],
    )
    try:
        out = branch_session.__wrapped__(TimelineTurnBody(turn=5))
        assert out["status"] == "branched"
        assert len(persisted) == 1
        ctx = persisted[0]["context"]
        meta = persisted[0]["metadata"]
        assert int(meta["turn_count"]) == 5
        assert int(ctx["turn_count"]) == 5
        assert ctx["scene"] == "road-t5"
        assert _hp(ctx) == 9
        assert not ctx.get("sandbox_world_id")
    finally:
        _restore_session(saved, had)


def test_branch_clone_failure_deletes_new_session(monkeypatch):
    from fastapi import HTTPException

    from api.routers.session import TimelineTurnBody, branch_session

    persisted = []
    deleted = []

    def _persist(pkg, **kwargs):
        persisted.append(pkg)
        return pkg["metadata"]["session_id"]

    monkeypatch.setattr("engine.session_store.persist_session", _persist)
    monkeypatch.setattr("api.routers.session.replace_session_turn_index", lambda *a, **k: None)
    monkeypatch.setattr("api.routers.session.delete_session", lambda sid: deleted.append(sid) or True)
    monkeypatch.setattr(
        "engine.memory_store.clone_session_memory_upto",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("clone down")),
    )

    saved, had = _install_session(
        session_id="parent-sid",
        context={
            "scene": "road-t5",
            "turn_count": 5,
            "memory_session_id": "parent-mem",
            "characters": [{"name": "Hero", "state": {"stats": {"hp": 9}}}],
        },
        turn_log=[
            {
                "turn": 5,
                "user_input": "walk",
                "_runtime": {
                    "draft_contexts": [
                        {
                            "scene": "road-t5",
                            "turn_count": 5,
                            "memory_session_id": "parent-mem",
                            "characters": [{"name": "Hero", "state": {"stats": {"hp": 9}}}],
                        }
                    ]
                },
            }
        ],
    )
    try:
        with pytest.raises(HTTPException) as ei:
            branch_session.__wrapped__(TimelineTurnBody(turn=5))
        assert ei.value.status_code == 500
        assert "memory" in str(ei.value.detail).lower()
        assert persisted
        assert deleted
        assert deleted[0] == persisted[0]["metadata"]["session_id"]
    finally:
        _restore_session(saved, had)
