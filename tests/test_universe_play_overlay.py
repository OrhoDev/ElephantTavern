"""Play facts stay in SQLite; authored universe.json is not rewritten."""

import json

from engine.universe_manager import (
    apply_universe_to_character,
    get_universe_state,
    mark_character_dead,
    save_universe_state,
    sync_character_progression,
)


def test_play_death_does_not_mutate_authored_pack(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.universe_manager.data_root", lambda: tmp_path)
    world = "play_overlay_world"
    pack = tmp_path / "worlds" / world / "universe.json"
    pack.parent.mkdir(parents=True)
    save_universe_state(world, {"flags": {"authored": True}, "dead_characters": []})

    assert mark_character_dead(world, "Kim Pine", session_id="s1") is True
    authored = json.loads(pack.read_text(encoding="utf-8"))
    assert authored.get("dead_characters") == []
    assert authored.get("flags", {}).get("authored") is True

    studio = get_universe_state(world, include_play=False)
    assert studio.get("dead_characters") == []

    merged = get_universe_state(world, include_play=True)
    assert "kim_pine" in merged.get("dead_characters", [])


def test_play_unlocks_apply_without_pack_write(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.universe_manager.data_root", lambda: tmp_path)
    world = "play_overlay_unlock"
    save_universe_state(world, {"flags": {"pack": 1}})
    synced = sync_character_progression(
        world,
        [{"name": "Scott Pilgrim", "state": {"unlocked_techniques": ["Bass Drop"]}}],
        session_id="s2",
    )
    assert "scott_pilgrim" in synced
    pack = json.loads(
        (tmp_path / "worlds" / world / "universe.json").read_text(encoding="utf-8")
    )
    overrides = pack.get("character_overrides") or {}
    assert "Bass Drop" not in str(overrides)

    char = apply_universe_to_character(
        world, {"name": "Scott Pilgrim", "state": {"unlocked_techniques": []}}
    )
    assert "Bass Drop" in (char.get("state") or {}).get("unlocked_techniques", [])
