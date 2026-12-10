"""World location authoring + client exposure."""

from __future__ import annotations

import json

import pytest

from api.init_runtime import sanitize_characters_for_client
from engine.memory_store import (
    bulk_set_attributes,
    create_entity,
    ensure_memory_event_id,
    ensure_schema,
    get_entity_id_by_name,
    get_location_parent_map,
    set_attribute,
)
from engine.studio.world_authoring import (
    load_locations,
    normalize_locations_list,
    save_locations,
    sync_world_locations_to_db,
)


def test_normalize_locations_list_dedupes_names():
    rows = normalize_locations_list([
        {"name": "Kitchen", "parent": "Apartment"},
        {"name": "kitchen", "parent": "Other"},
    ])
    assert len(rows) == 1
    assert rows[0]["name"] == "Kitchen"


def test_normalize_locations_list_keeps_same_name_with_different_ids():
    rows = normalize_locations_list([
        {"id": "market_north", "name": "Market", "parent": "North", "description": "Fish"},
        {"id": "market_south", "name": "Market", "parent": "South", "description": "Cloth"},
        {"id": "market_north", "name": "Market", "parent": "Ignored", "description": "dup"},
    ])
    assert [row["id"] for row in rows] == ["market_north", "market_south"]
    assert rows[0]["description"] == "Fish"
    assert rows[1]["parent"] == "South"


def test_save_locations_removes_dropped_places_only(tmp_path, monkeypatch):
    world_id = "locworld"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    save_locations(world_id, [
        {"id": "kitchen", "name": "Kitchen", "parent": "Apartment"},
        {"id": "hall", "name": "Hall", "parent": "Apartment"},
    ])
    create_entity("Ren", "character", world_id=world_id)
    create_entity("Lantern", "item", world_id=world_id)
    create_entity("Hall", "location", world_id="other_world")

    save_locations(world_id, [
        {"id": "kitchen", "name": "Kitchen", "parent": "Apartment"},
    ])

    parent_map = get_location_parent_map(world_id=world_id)
    assert parent_map.get("kitchen") == "Apartment"
    assert "hall" not in parent_map
    assert get_entity_id_by_name("Hall", world_id=world_id) is None
    assert get_entity_id_by_name("Ren", world_id=world_id) is not None
    assert get_entity_id_by_name("Lantern", world_id=world_id) is not None
    assert get_entity_id_by_name("Hall", world_id="other_world") is not None


def test_save_and_load_locations(tmp_path, monkeypatch):
    world_id = "locworld"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text(json.dumps({"world_name": "Loc World"}), encoding="utf-8")

    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    saved = save_locations(world_id, [
        {"name": "Kitchen", "parent": "Jordan and Ren's Apartment", "description": "Galley kitchen."},
        {"name": "Living Room", "parent": "Jordan and Ren's Apartment"},
    ])
    assert len(saved) == 2
    loaded = load_locations(world_id)
    assert loaded[0]["parent"] == "Jordan and Ren's Apartment"
    assert (world_dir / "locations.json").is_file()

    parent_map = get_location_parent_map(world_id=world_id)
    assert parent_map.get("kitchen") == "Jordan and Ren's Apartment"


def test_sanitize_characters_attaches_current_location(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    eid = create_entity("Ren Carver", "character", world_id="test")
    ctx = {
        "memory_session_id": "sess_ui",
        "turn_count": 1,
        "scene": "Apartment",
        "memory_isolated": False,
        "world": "test",
        "characters": [{"name": "Ren Carver"}],
    }
    sid = ensure_memory_event_id(ctx)
    bulk_set_attributes(
        [
            {
                "entity_id": eid,
                "key": "location.current",
                "value": "Living Room",
                "value_type": "text",
                "source": "analyst",
                "session_id": sid,
                "turn_number": 1,
            }
        ]
    )

    out = sanitize_characters_for_client(
        [{"name": "Ren Carver", "state": {}}],
        "ashfall_crossing",
        memory_isolated=False,
        play_context=ctx,
    )
    assert out[0].get("current_location") == "Living Room"


def test_sanitize_present_cast_does_not_show_other_site(tmp_path, monkeypatch):
    """Cast presence + scene win over a leftover cafe/home location.current."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    eid = create_entity("Ren Carver", "character", world_id="test")
    ctx = {
        "memory_session_id": "sess_ui_site",
        "turn_count": 4,
        "scene": "Apartment",
        "memory_isolated": False,
        "world": "test",
        "characters": [{"name": "Ren Carver"}],
    }
    sid = ensure_memory_event_id(ctx)
    bulk_set_attributes(
        [
            {
                "entity_id": eid,
                "key": "location.current",
                "value": "Second Cup",
                "value_type": "text",
                "source": "analyst",
                "session_id": sid,
                "turn_number": 2,
            }
        ]
    )
    out = sanitize_characters_for_client(
        [{"name": "Ren Carver", "state": {}}],
        "ashfall_crossing",
        memory_isolated=False,
        play_context=ctx,
    )
    assert out[0].get("current_location") == "Apartment"


def test_sanitize_skips_location_when_memory_isolated():
    out = sanitize_characters_for_client(
        [{"name": "Ren Carver", "state": {}}],
        "ashfall_crossing",
        memory_isolated=True,
    )
    assert "current_location" not in out[0]


def test_sanitize_hydrates_sandbox_graph_when_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    sandbox = "dm_abc123abc123"
    eid = create_entity("Nyx", "character", world_id=sandbox)
    ctx = {
        "memory_session_id": "dm-sess-ui",
        "turn_count": 2,
        "scene": "Alley",
        "memory_isolated": True,
        "chat_mode": "character_dm",
        "sandbox_world_id": sandbox,
        "world": sandbox,
        "characters": [{"name": "Nyx"}],
    }
    sid = ensure_memory_event_id(ctx)
    bulk_set_attributes(
        [
            {
                "entity_id": eid,
                "key": "location.current",
                "value": "Alley",
                "value_type": "text",
                "source": "analyst",
                "session_id": sid,
                "turn_number": 2,
            }
        ]
    )
    out = sanitize_characters_for_client(
        [{"name": "Nyx", "state": {}}],
        sandbox,
        memory_isolated=True,
        play_context=ctx,
    )
    assert out[0].get("current_location") == "Alley"
