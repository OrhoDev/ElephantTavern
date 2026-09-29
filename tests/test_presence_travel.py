"""Presence travel: player-only location stamp on scene commit."""

from __future__ import annotations

import copy

from engine.location_context import commit_scene_move


class _SM:
    def __init__(self):
        self.characters = {}
        self.world_name = "test"


def _ctx(scene="Apartment", **overrides):
    ctx = {
        "scene": scene,
        "user_character": "Jack Doyle",
        "turn_count": 3,
        "memory_session_id": "presence-travel-test",
        "characters": [
            {"name": "Jack Doyle", "type": "persona", "state": {}, "location": {"current": scene}},
            {
                "name": "Kim Pine",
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
        lambda name, world_id=None: 1 if name == "Jack Doyle" else None,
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
