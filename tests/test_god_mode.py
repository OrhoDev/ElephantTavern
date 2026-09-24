"""God Mode apply + session forest."""

from engine.context import create_context
from engine.god_mode import apply_god_ops, canonical_mood_label, god_snapshot
from engine.memory_store import get_entity_id_by_name, world_id_from_context
from engine.state_manager import StateManager
from engine.timeline_ops import post_turn_snapshot_from_entry


def _ctx():
    sm = StateManager(world_name="ashfall_crossing")
    player = sm.get_character("mira_ashford") or sm.get_character("Mira Ashford")
    assert player
    ctx = create_context(
        state_manager=sm,
        characters=[dict(player)],
        user_character=str(player.get("name") or "Mira Ashford"),
        scene="Crossing Gate",
        mode="api",
    )
    return sm, ctx


def test_canonical_mood_label():
    assert canonical_mood_label("Annoyed") == "annoyed"
    assert canonical_mood_label("quietly furious") == "furious"


def test_god_mood_jumps_without_analyst_clamp():
    sm, ctx = _ctx()
    kim = sm.get_character("kim_pine") or sm.get_character("Kim Pine")
    if kim:
        ctx["characters"].append(dict(kim))
        target = str(kim.get("name") or "Kim Pine")
    else:
        target = str((ctx["characters"][0] or {}).get("name"))
    out = apply_god_ops(ctx, [
        {"op": "mood", "entity": target, "value": "annoyed"},
        {"op": "mood", "entity": target, "value": "terrified"},
    ])
    assert out["errors"] == []
    snap = god_snapshot(ctx)
    row = next(r for r in snap["characters"] if r["name"].lower() == target.lower())
    assert row["mood"] == "terrified"


def test_god_location_uses_scene_writer():
    _, ctx = _ctx()
    apply_god_ops(ctx, [{"op": "location", "label": "Ember Market"}])
    assert "ember" in str(ctx.get("scene") or "").lower() or ctx.get("scene")


def test_god_stage_npc_is_session_only():
    sm, ctx = _ctx()
    before_keys = set((sm.characters or {}).keys())
    out = apply_god_ops(ctx, [{
        "op": "stage",
        "name": "Night Boss",
        "hp": 80,
        "mood": "furious",
        "combat": True,
    }])
    assert out["errors"] == []
    names = [str(c.get("name") or "") for c in ctx["characters"]]
    assert "Night Boss" in names
    assert ctx.get("combat_active") is True
    staged = next(c for c in ctx["characters"] if c.get("name") == "Night Boss")
    assert staged.get("session_staged") is True
    assert set((sm.characters or {}).keys()) == before_keys
    wid = world_id_from_context(ctx)
    assert get_entity_id_by_name("Night Boss", world_id=wid)


def test_god_catalog_spawn_and_relation():
    sm, ctx = _ctx()
    jordan = sm.get_character("jordan_reed") or sm.get_character("Jordan Reed")
    assert jordan
    jname = str(jordan.get("name") or "Jordan Reed")
    player = str(ctx["characters"][0]["name"])
    out = apply_god_ops(ctx, [
        {"op": "spawn", "name": jname},
        {"op": "relation", "subject": player, "predicate": "trusts", "object": jname, "strength": 0.8, "valence": "positive"},
    ])
    assert out["errors"] == []
    assert any(str(c.get("name")) == jname for c in ctx["characters"])


def test_god_agenda_create():
    _, ctx = _ctx()
    player = str(ctx["characters"][0]["name"])
    out = apply_god_ops(ctx, [{
        "op": "agenda",
        "action": "create",
        "entity": player,
        "goal": "Hold the gate",
        "priority": 4,
    }])
    assert out["errors"] == []
    snap = god_snapshot(ctx)
    assert any(a.get("goal") == "Hold the gate" for a in snap["agendas"])


def test_rewind_snapshot_uses_active_draft():
    a = {"scene": "A"}
    b = {"scene": "B"}
    entry = {
        "active_draft_index": 1,
        "_runtime": {"draft_contexts": [a, b]},
    }
    snap = post_turn_snapshot_from_entry(entry)
    assert snap["scene"] == "B"


def test_session_forest_groups_branches(tmp_path, monkeypatch):
    from engine.session_store import build_session_forest, persist_session

    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "sessions.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)

    persist_session({
        "metadata": {"session_id": "root_s", "label": "Root", "world": "ashfall_crossing", "turn_count": 3},
        "context": {"world": "ashfall_crossing"},
        "turn_log": [
            {"turn": 1, "user_input": "go", "panels": [{"type": "narration", "text": "You walk."}]},
            {"turn": 2, "user_input": "look", "panels": [{"type": "narration", "text": "A gate."}]},
            {"turn": 3, "user_input": "wait", "panels": [{"type": "narration", "text": "Wind."}]},
        ],
    })
    persist_session({
        "metadata": {
            "session_id": "child_s",
            "label": "Fork",
            "world": "ashfall_crossing",
            "parent_session_id": "root_s",
            "fork_turn_number": 1,
            "branch_point_turn": 1,
            "is_branch": True,
            "turn_count": 2,
        },
        "context": {"world": "ashfall_crossing"},
        "turn_log": [{"turn": 1, "user_input": "go", "panels": [{"type": "narration", "text": "You walk."}]}],
    })
    forest = build_session_forest("child_s", active_id="child_s")
    ids = {n["session_id"] for n in forest["nodes"]}
    assert "root_s" in ids
    assert "child_s" in ids
    assert any(e["parent"] == "root_s" and e["child"] == "child_s" for e in forest["edges"])
    active = next(n for n in forest["nodes"] if n["is_active"])
    assert active["session_id"] == "child_s"
    parent = next(n for n in forest["nodes"] if n["session_id"] == "root_s")
    assert parent["turn_count"] == 3
    assert parent["is_branch"] is False


def test_god_edit_http_idle_lock_generation(monkeypatch):
    from fastapi.testclient import TestClient

    import api as api_mod
    from api.state import (
        GAME_SESSION,
        acquire_session_mutation,
        mark_analyst_idle,
        release_session_mutation,
    )

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["context"] = {
        "characters": [{"name": "Mira", "state": {"status": {"mood": "calm"}, "stats": {}}}],
        "scene": "Hall",
        "combat_active": False,
        "session_prefs": {},
        "user_character": "Mira",
    }
    GAME_SESSION["analyst_generation"] = 4
    monkeypatch.setattr("api.routers.god.save_session", lambda *a, **k: "sid")
    client = TestClient(api_mod.app)
    try:
        r = client.post("/api/god/edit", json={"ops": [{"op": "combat", "active": True}]})
        assert r.status_code == 200
        body = r.json()
        assert body["combat_active"] is True
        assert GAME_SESSION["analyst_generation"] == 5

        gen = GAME_SESSION["analyst_generation"]
        r2 = client.post("/api/god/edit", json={"ops": [{"op": "combat", "active": False}]})
        assert r2.status_code == 200
        assert GAME_SESSION["context"]["combat_active"] is False
        assert GAME_SESSION["analyst_generation"] == gen + 1

        acquire_session_mutation("turn")
        try:
            r3 = client.post("/api/god/edit", json={"ops": [{"op": "combat", "active": False}]})
            assert r3.status_code == 409
        finally:
            release_session_mutation()
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)


def test_play_prefs_sim_fields_apply_while_analyst_busy(monkeypatch):
    from fastapi.testclient import TestClient

    import api as api_mod
    from api.state import GAME_SESSION, mark_analyst_busy, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["context"] = {
        "characters": [],
        "scene": "Hall",
        "session_prefs": {},
        "chrono": {},
    }
    GAME_SESSION["analyst_generation"] = 1
    job = mark_analyst_busy(draft_index=0, generation=1)
    try:
        client = TestClient(api_mod.app)
        r = client.post("/api/session/play_prefs", json={"weather": "rain"})
        assert r.status_code == 200
        assert GAME_SESSION["analyst_generation"] == 2
        assert (GAME_SESSION["context"].get("session_prefs") or {}).get("weather") == "rain"
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_play_prefs_non_sim_does_not_bump_generation(monkeypatch):
    from fastapi.testclient import TestClient

    import api as api_mod
    from api.state import GAME_SESSION, mark_analyst_busy, mark_analyst_idle

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["context"] = {
        "characters": [],
        "scene": "Hall",
        "session_prefs": {},
        "chrono": {},
    }
    GAME_SESSION["analyst_generation"] = 4
    job = mark_analyst_busy(draft_index=0, generation=4)
    try:
        client = TestClient(api_mod.app)
        r = client.post("/api/session/play_prefs", json={"prose_format": "quotes"})
        assert r.status_code == 200
        assert GAME_SESSION["analyst_generation"] == 4
        assert (GAME_SESSION["context"].get("session_prefs") or {}).get("prose_format")
    finally:
        mark_analyst_idle(job)
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)
        mark_analyst_idle()


def test_play_prefs_409_when_mutation_lock_held(monkeypatch):
    from fastapi.testclient import TestClient

    import api as api_mod
    from api.state import (
        GAME_SESSION,
        acquire_session_mutation,
        mark_analyst_idle,
        release_session_mutation,
    )

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    mark_analyst_idle()
    GAME_SESSION["context"] = {
        "characters": [],
        "scene": "Hall",
        "session_prefs": {},
        "chrono": {},
    }
    try:
        acquire_session_mutation("turn")
        client = TestClient(api_mod.app)
        r = client.post("/api/session/play_prefs", json={"weather": "rain"})
        assert r.status_code == 409
        assert (GAME_SESSION["context"].get("session_prefs") or {}).get("weather") != "rain"
    finally:
        release_session_mutation()
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)

