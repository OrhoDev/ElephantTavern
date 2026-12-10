"""Presence travel: player-only location stamp on scene commit."""

from __future__ import annotations

import copy

from engine.location import commit_scene_move


class _SM:
    def __init__(self):
        self.characters = {}
        self.world_name = "test"


def _ctx(scene="Apartment", **overrides):
    ctx = {
        "scene": scene,
        "user_character": "Jordan Reed",
        "turn_count": 3,
        "memory_session_id": "presence-travel-test",
        "characters": [
            {"name": "Jordan Reed", "type": "persona", "state": {}, "location": {"current": scene}},
            {
                "name": "Ren Carver",
                "character_id": "kim",
                "state": {},
                "location": {"current": "Kitchen"},
            },
        ],
        "state_manager": _SM(),
        "session_locations": [{"name": scene}, {"name": "Video Store"}],
    }
    ctx.update(overrides)
    return ctx


def test_commit_scene_move_stamps_player_only_inline():
    ctx = _ctx()
    info = commit_scene_move(ctx, "Video Store")
    assert info and info["label"] == "Video Store"
    player = ctx["characters"][0]
    kim = ctx["characters"][1]
    assert player["location"]["current"] == "Video Store"
    assert kim["location"]["current"] == "Kitchen"


def test_stamp_player_on_scene_commit_sqlite(monkeypatch):
    ctx = _ctx()
    writes = []

    def fake_set_attribute(*args, **kwargs):
        writes.append((args, kwargs))

    monkeypatch.setattr(
        "engine.memory_store.set_attribute",
        fake_set_attribute,
    )
    monkeypatch.setattr(
        "engine.memory_store.get_entity_id_by_name",
        lambda name, world_id=None: 1 if name == "Jordan Reed" else None,
    )
    monkeypatch.setattr(
        "engine.memory_store.world_id_from_context",
        lambda context: 1,
    )
    monkeypatch.setattr(
        "engine.memory_store.ensure_memory_event_id",
        lambda context: 99,
    )

    commit_scene_move(ctx, "Video Store")
    assert len(writes) == 1
    args = writes[0][0]
    assert args[1] == "location.current"
    assert args[2] == "Video Store"


def test_stamp_failure_keeps_the_previous_location(monkeypatch):
    from engine.presence.travel import stamp_player_on_scene_commit

    ctx = _ctx()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("disk")

    monkeypatch.setattr("engine.memory_store.set_attribute", _boom)
    monkeypatch.setattr(
        "engine.memory_store.get_entity_id_by_name",
        lambda name, world_id=None: 1 if name == "Jordan Reed" else None,
    )
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda context: 1)
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda context: 99)

    try:
        stamp_player_on_scene_commit(ctx, "Video Store")
    except RuntimeError as ex:
        assert "disk" in str(ex)
    else:
        raise AssertionError("stamp failure must surface")
    assert ctx["characters"][0]["location"]["current"] == "Apartment"
    assert ctx["characters"][1]["location"]["current"] == "Kitchen"


def test_failed_stamp_write_keeps_scene_and_player_on_the_previous_place(monkeypatch):
    """Scene label stays with the stamp when ``location.current`` cannot be written."""
    ctx = _ctx()
    ctx["_soft_travel_label"] = "Somewhere"
    ctx["_pending_site_cue"] = "Somewhere"
    diagnostics = {}

    def _boom(*_args, **_kwargs):
        raise RuntimeError("disk")

    monkeypatch.setattr("engine.memory_store.set_attribute", _boom)
    monkeypatch.setattr(
        "engine.memory_store.get_entity_id_by_name",
        lambda name, world_id=None: 1 if name == "Jordan Reed" else None,
    )
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda context: 1)
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda context: 99)

    info = commit_scene_move(
        ctx, "Video Store", source="narrator", diagnostics=diagnostics
    )
    assert info is None
    assert ctx["scene"] == "Apartment"
    assert ctx["characters"][0]["location"]["current"] == "Apartment"
    assert ctx["characters"][1]["location"]["current"] == "Kitchen"
    assert "_scene_move" not in ctx
    assert "scene_move" not in diagnostics
    assert "explicit_location_move" not in diagnostics
    assert ctx.get("_explicit_location_move_turn") is None
    assert ctx["_soft_travel_label"] == "Somewhere"
    assert ctx["_pending_site_cue"] == "Somewhere"
