"""Opt-in Character DM import memory scan (sandbox-only, parked sessions)."""

from __future__ import annotations

import json

import pytest

from engine.import_memory_scan import (
    ImportMemoryScanError,
    chunk_turn_log,
    get_import_memory_scan,
    run_import_memory_scan_now,
    start_import_memory_scan,
)
from tests.helpers.chat_import_fixtures import st_jsonl as _st_jsonl


def test_chunk_turn_log_skips_empty_and_respects_cap():
    log = [
        {"turn": 0, "panels": []},
        {"turn": 1, "user_input": "hi", "panels": [{"type": "narration", "text": "ok"}]},
        {"turn": 2, "user_input": "yo", "panels": [{"type": "dialogue", "text": "hey"}]},
        {"turn": 3, "user_input": "later", "panels": [{"type": "narration", "text": "bye"}]},
    ]
    chunks = chunk_turn_log(log, chunk_size=2, max_turns=2)
    assert len(chunks) == 1
    assert [e["turn"] for e in chunks[0]] == [1, 2]


def test_scan_rejects_non_dm(monkeypatch):
    monkeypatch.setattr(
        "engine.context.load_session",
        lambda _sid: {
            "metadata": {"chat_mode": "world", "label": "Ashfall"},
            "context": {"chat_mode": "world", "memory_isolated": False, "scene": "Gate"},
            "turn_log": [
                {"turn": 1, "user_input": "hi", "panels": [{"type": "narration", "text": "ok"}]}
            ],
        },
    )
    with pytest.raises(ImportMemoryScanError, match="Character DM"):
        start_import_memory_scan("world-session")
    assert get_import_memory_scan("world-session") is None


def _park_imported_session(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "characters.json").write_text("{}", encoding="utf-8")
    standalone = worlds / "standalone"
    standalone.mkdir()
    (standalone / "config.json").write_text("{}", encoding="utf-8")
    (standalone / "characters.json").write_text("{}", encoding="utf-8")
    (standalone / "world.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("engine.authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.character_storage.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.dm_sandbox.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.studio.library_manager.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.catalog_resolve.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)

    sess_db = tmp_path / "saves" / "engine.db"
    sess_db.parent.mkdir()
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "saves" / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()

    from engine.chat_import import import_chats_to_sessions, parse_sillytavern_jsonl

    parsed = parse_sillytavern_jsonl(_st_jsonl(), "nyx.jsonl")
    out = import_chats_to_sessions(parsed)
    return out["sessions"][0]["session_id"]


def test_scan_parked_session_does_not_touch_game_session(tmp_path, monkeypatch):
    sid = _park_imported_session(tmp_path, monkeypatch)
    from api.state import GAME_SESSION

    sentinel = {"marker": "live"}
    GAME_SESSION["session_id"] = "other-live"
    GAME_SESSION["context"] = sentinel

    pipeline_calls = []
    promote_calls = []

    def fake_pipeline(message, context, ask_fn, persist_changes=True, **_kw):
        pipeline_calls.append({"persist_changes": persist_changes, "message": message})
        assert persist_changes is False
        context["world_state"] = "scanned"
        return {
            "status": "success",
            "extractions": [
                {
                    "type": "milestone",
                    "content": "They met in the alley.",
                    "committed": True,
                    "confidence": 0.9,
                }
            ],
        }

    def fake_promote(context, extractions):
        promote_calls.append(list(extractions or []))
        return {"promoted": 1}

    monkeypatch.setattr("engine.analyst.execute_analyst_pipeline", fake_pipeline)
    monkeypatch.setattr("engine.dm_sandbox.maybe_promote_sandbox_lore", fake_promote)

    persist_calls = []

    def fake_persist(ese_out, context, **kw):
        persist_calls.append(
            {
                "session_id": kw.get("session_id"),
                "memory_session_id": context.get("memory_session_id"),
            }
        )

    monkeypatch.setattr("engine.ese_apply.persist_applied_ese_ops", fake_persist)

    result = run_import_memory_scan_now(sid, ask_fn=lambda *_a, **_k: "")
    assert result["status"] == "done"
    assert result["turns_scanned"] >= 1
    assert result["extraction_count"] >= 1
    assert pipeline_calls
    assert all(c["persist_changes"] is False for c in pipeline_calls)
    assert promote_calls
    assert persist_calls
    assert persist_calls[0]["session_id"]

    from engine.context import load_session

    pkg = load_session(sid)
    assert (pkg.get("context") or {}).get("world_state") == "scanned"
    world = str((pkg.get("metadata") or {}).get("world") or "")
    assert world.lower() != "unknown"
    assert world.lower().startswith("dm_") or str((pkg.get("context") or {}).get("sandbox_world_id") or "").startswith("dm_")
    assert GAME_SESSION.get("session_id") == "other-live"
    assert GAME_SESSION.get("context") is sentinel
    json.dumps(result)


def test_maybe_merge_live_session_uses_fn_not_api_state(monkeypatch):
    from engine.import_memory_scan import _maybe_merge_live_session

    calls = []
    monkeypatch.setattr(
        "engine.roster_merge.merge_character_roster_from_snapshot",
        lambda live, work, turn_no=None: calls.append((live, work)),
    )
    work = {"characters": []}
    live = {"session_id": "abc", "context": {"x": 1}}
    _maybe_merge_live_session("abc", work, live_session_fn=lambda: live)
    assert calls
    assert calls[0][0] is live["context"]
    calls.clear()
    _maybe_merge_live_session("abc", work, live_session_fn=None)
    assert not calls
    _maybe_merge_live_session("other", work, live_session_fn=lambda: live)
    assert not calls


def test_maybe_merge_skips_live_session_that_moved_past_scan():
    from engine.import_memory_scan import _maybe_merge_live_session

    work = {
        "turn_count": 5,
        "scene": "alley",
        "characters": [{"name": "Nyx", "state": {"stats": {"hp": 3}}}],
    }
    ahead = {
        "turn_count": 30,
        "scene": "throne",
        "characters": [{"name": "Nyx", "state": {"stats": {"hp": 100}}}],
    }
    _maybe_merge_live_session(
        "scan-sid",
        work,
        live_session_fn=lambda: {"session_id": "scan-sid", "context": ahead},
    )
    assert ahead["scene"] == "throne"
    assert ahead["characters"][0]["state"]["stats"]["hp"] == 100

    same = {
        "turn_count": 5,
        "scene": "throne",
        "characters": [{"name": "Nyx", "state": {"stats": {"hp": 100}}}],
    }
    _maybe_merge_live_session(
        "scan-sid",
        work,
        live_session_fn=lambda: {"session_id": "scan-sid", "context": same},
    )
    assert same["scene"] == "alley"
    assert same["characters"][0]["state"]["stats"]["hp"] == 3

    other = {
        "turn_count": 5,
        "scene": "throne",
        "characters": [{"name": "Nyx", "state": {"stats": {"hp": 100}}}],
    }
    _maybe_merge_live_session(
        "scan-sid",
        work,
        live_session_fn=lambda: {"session_id": "other-live", "context": other},
    )
    assert other["scene"] == "throne"
    assert other["characters"][0]["state"]["stats"]["hp"] == 100


def test_engine_import_and_studio_modules_do_not_import_api_state():
    import inspect

    import engine.import_memory_scan as ims
    import engine.studio.library_manager as lm
    import engine.studio.world_authoring as wa

    for mod in (ims, lm, wa):
        src = inspect.getsource(mod)
        assert "from api.state import" not in src
        assert "from api.init_runtime import" not in src
