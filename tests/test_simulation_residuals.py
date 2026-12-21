"""World-attr re-sync, character purge, and idle studio reload."""

from __future__ import annotations

import json

import pytest

from api.state import (
    SessionBusyError,
    acquire_session_mutation,
    release_session_mutation,
)
from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.memory_store import (
    bootstrap_world_to_db,
    count_episodic_for_session,
    get_active_attributes,
    get_entity_id_by_name,
    log_event,
    purge_character_from_db,
    sync_world_rules_to_db,
)
from engine.studio import library_manager
from engine.studio import world_authoring
from engine.studio.world_authoring import mark_studio_dirty_if_active


def test_sync_world_rules_to_db_updates_and_drops_stale():
    bootstrap_world_to_db(
        "lore_sync",
        {"setting": "Old town.", "sections": {"law": "No flying."}},
        {},
    )
    eid = get_entity_id_by_name("lore_sync", world_id="lore_sync")
    assert eid is not None
    attrs = get_active_attributes(int(eid))
    assert attrs["world.setting"] == "Old town."
    assert attrs["world.rule.law"] == "No flying."

    sync_world_rules_to_db(
        {"setting": "New city.", "sections": {"currency": "Ash coins."}},
        world_id="lore_sync",
    )
    attrs2 = get_active_attributes(int(eid))
    assert attrs2["world.setting"] == "New city."
    assert attrs2["world.rule.currency"] == "Ash coins."
    assert not str(attrs2.get("world.rule.law") or "").strip()

    sync_world_rules_to_db(
        {"setting": "New city.", "sections": {"currency": "Ash coins."}},
        world_id="lore_sync",
    )
    attrs3 = get_active_attributes(int(eid))
    assert attrs3["world.setting"] == "New city."
    assert not str(attrs3.get("world.rule.law") or "").strip()


def test_purge_character_from_db_drops_entity_keeps_events():
    bootstrap_world_to_db(
        "purge_camp",
        {"setting": "Camp."},
        {
            "jordan": {
                "name": "Jordan",
                "type": "character",
                "state": {"stats": {"hp": 50}},
            }
        },
    )
    eid = get_entity_id_by_name("Jordan", world_id="purge_camp")
    assert eid is not None
    log_event(42, 1, "turn", "Jordan was here.", witnesses=["Jordan"])
    assert count_episodic_for_session("42") == 1

    counts = purge_character_from_db("purge_camp", "Jordan")
    assert counts.get("entities", 0) == 1
    assert get_entity_id_by_name("Jordan", world_id="purge_camp") is None
    assert count_episodic_for_session("42") == 1


@pytest.fixture
def isolated_char_world(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True)
    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)
    monkeypatch.setattr(library_manager, "WORLDS_DIR", worlds)
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", worlds)

    for wid in ("standalone", "camp"):
        wdir = worlds / wid
        wdir.mkdir()
        (wdir / "config.json").write_text(json.dumps({"world_name": wid}), encoding="utf-8")

    cs.save_library_character(
        "jordan",
        {"name": "Jordan", "personality": "Cool.", "world_fields": {}},
    )
    yield tmp_path


def test_world_unlink_purges_entity(isolated_char_world, monkeypatch):
    marked = []
    monkeypatch.setattr(
        "engine.studio.world_authoring.mark_studio_dirty_if_active",
        lambda _gs, wid: marked.append(wid),
    )
    library_manager.link_character_to_world("camp", "jordan")
    bootstrap_world_to_db(
        "camp",
        {"setting": "Camp."},
        {"jordan": {"name": "Jordan", "type": "character", "state": {"stats": {"hp": 40}}}},
    )
    assert get_entity_id_by_name("Jordan", world_id="camp") is not None
    log_event(7, 1, "turn", "Camp night.", witnesses=["Jordan"])

    out = library_manager.delete_studio_character("camp", "jordan")
    assert out["status"] == "removed_from_world"
    assert get_entity_id_by_name("Jordan", world_id="camp") is None
    assert count_episodic_for_session("7") == 1
    assert "camp" in marked


def test_library_purge_drops_world_entity_decouple_does_not(isolated_char_world, monkeypatch):
    monkeypatch.setattr(
        "engine.studio.world_authoring.mark_studio_dirty_if_active",
        lambda *_a, **_k: None,
    )
    library_manager.link_character_to_world("camp", "jordan")
    bootstrap_world_to_db(
        "camp",
        {"setting": "Camp."},
        {"jordan": {"name": "Jordan", "type": "character", "state": {"stats": {"hp": 40}}}},
    )
    eid = get_entity_id_by_name("Jordan", world_id="camp")
    assert eid is not None

    library_manager.delete_studio_character("standalone", "jordan", resolve="decouple")
    assert get_entity_id_by_name("Jordan", world_id="camp") == eid
    assert cs.load_library_character("jordan") is None

    cs.save_library_character("mira", {"name": "Mira", "personality": "Sharp.", "world_fields": {}})
    library_manager.link_character_to_world("camp", "mira")
    bootstrap_world_to_db(
        "camp",
        {"setting": "Camp."},
        {"mira": {"name": "Mira", "type": "character", "state": {"stats": {"hp": 40}}}},
    )
    assert get_entity_id_by_name("Mira", world_id="camp") is not None
    deleted = library_manager.delete_studio_character("standalone", "mira", resolve="purge")
    assert deleted["status"] == "deleted"
    assert get_entity_id_by_name("Mira", world_id="camp") is None


class _ReloadSM:
    def __init__(self, world_name="ash_test"):
        self.world_name = world_name
        self.reloads = 0

    def reload_from_disk(self):
        self.reloads += 1


def test_mark_studio_dirty_reloads_when_lock_is_free():
    sm = _ReloadSM()
    session = {"context": {"state_manager": sm}, "studio_dirty": True}
    mark_studio_dirty_if_active(session, "ash_test")
    assert sm.reloads == 1
    assert "studio_dirty" not in session


def test_mark_studio_dirty_sets_flag_when_busy():
    sm = _ReloadSM()
    session = {"context": {"state_manager": sm}}
    acquire_session_mutation("a turn")
    try:
        mark_studio_dirty_if_active(session, "ash_test")
        assert sm.reloads == 0
        assert session.get("studio_dirty") is True
        with pytest.raises(SessionBusyError):
            acquire_session_mutation("probe")
    finally:
        release_session_mutation()
    acquire_session_mutation("after")
    release_session_mutation()


def test_unlink_and_bar_writes_mark_the_live_session(monkeypatch):
    from api.routers import library as lib
    from api.state import GAME_SESSION

    marked = []
    monkeypatch.setattr(
        "engine.studio.world_authoring.mark_studio_dirty_if_active",
        lambda _session, wid: marked.append(wid),
    )
    monkeypatch.setattr("engine.library_ops.unlink_technique", lambda *_a, **_k: {"ok": True})
    monkeypatch.setattr("engine.library_ops.unlink_item", lambda *_a, **_k: {"ok": True})
    monkeypatch.setattr("engine.library_ops.unlink_track", lambda *_a, **_k: {"ok": True})
    monkeypatch.setattr(
        "engine.library.bars.create_bar",
        lambda data: {"id": "hp", "name": data["name"]},
    )
    monkeypatch.setattr(
        "engine.library.bars.update_bar",
        lambda bar_id, patch: {"id": bar_id, "name": patch.get("name")},
    )
    monkeypatch.setattr(
        "engine.library.bars.delete_bar",
        lambda bar_id: {"deleted": True, "id": bar_id},
    )

    class _SM:
        world_name = "Ash_Test"

    saved_ctx = GAME_SESSION.get("context")
    GAME_SESSION["context"] = {"state_manager": _SM()}
    try:
        world = lib.LibraryLinkBody(world_id="Ash_Test")
        lib.library_unlink_technique("t1", world)
        lib.library_unlink_item("i1", lib.LibraryLinkBody(char_world="Ash_Test"))
        lib.library_unlink_track("tr1", world)
        lib.library_create_bar(lib.LibraryBarBody(name="HP"))
        lib.library_update_bar("hp", lib.LibraryBarPatchBody(name="Health"))
        lib.library_delete_bar("hp")
    finally:
        if saved_ctx is None:
            GAME_SESSION.pop("context", None)
        else:
            GAME_SESSION["context"] = saved_ctx

    assert marked == ["ash_test"] * 6
