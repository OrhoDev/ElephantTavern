"""Spatial context: session_snapshot grouping and Lane R location suffixes."""

from __future__ import annotations

import pytest

from engine.location_context import (
    belongs_at_site,
    build_location_index,
    build_session_snapshot_text,
    collect_scene_character_locations,
    off_scene_location_clause,
    site_key,
)
from engine.memory_store import (
    create_entity,
    ensure_schema,
    get_location_parent_map,
    set_attribute,
)
from engine.referenced_entities import build_referenced_entities_block
from tests.test_referenced_entities import _mock_state


def test_session_snapshot_simple_when_no_character_locations():
    text = build_session_snapshot_text(
        "Market square",
        [{"name": "Jack"}, {"name": "Kim"}],
        {},
        {},
    )
    assert text == "# CURRENT LOCATION\nMarket square"


def test_session_snapshot_single_shared_room():
    text = build_session_snapshot_text(
        "Apartment",
        [{"name": "Jack"}, {"name": "Kim"}],
        {"Jack": "Kitchen", "Kim": "Kitchen"},
        {},
    )
    assert text == "# CURRENT LOCATION\nKitchen"


def test_session_snapshot_multi_room_shared_parent():
    text = build_session_snapshot_text(
        "Jack and Kim's Apartment",
        [{"name": "Jack Doyle"}, {"name": "Kim Pine"}],
        {"Jack Doyle": "Kitchen", "Kim Pine": "Living Room"},
        {"kitchen": "Jack and Kim's Apartment", "living room": "Jack and Kim's Apartment"},
    )
    assert "Active Location: Jack and Kim's Apartment" in text
    assert "- Jack Doyle is currently in the Kitchen." in text
    assert "- Kim Pine is currently in the Living Room." in text


def test_session_snapshot_multi_room_without_parent_map():
    text = build_session_snapshot_text(
        "Downtown",
        [{"name": "Jack"}, {"name": "Kim"}],
        {"Jack": "Costco", "Kim": "Apartment"},
        {},
    )
    assert "Active Location: Downtown" in text
    assert "Costco" in text
    assert "Apartment" in text


def test_collect_scene_character_locations():
    locs = collect_scene_character_locations(
        [{"name": "Jack"}, {"name": "Kim"}],
        {"Jack": 1, "Kim": 2},
        {1: {"location.current": "Kitchen"}, 2: {"status.mood": "tired"}},
    )
    assert locs == {"Jack": "Kitchen"}


def test_off_scene_location_clause():
    assert "at Costco" in off_scene_location_clause("Costco")
    assert off_scene_location_clause(None) == " (not in scene; reference only)"


def test_site_key_walks_to_the_parent_root():
    index = build_location_index([
        {"id": "apartment", "name": "The Apartment", "parent": ""},
        {"id": "kitchen", "name": "Kitchen", "parent": "The Apartment"},
        {"id": "living-room", "name": "Living Room", "parent": "The Apartment"},
        {"id": "ember_market", "name": "Ember Market", "parent": ""},
        {"id": "ember_market_north", "name": "North Corner (Ember Market)", "parent": "Ember Market"},
    ])
    assert site_key("Kitchen", index) == site_key("Living Room", index)
    assert site_key("Kitchen", index) == site_key("The Apartment", index)
    assert site_key("North Corner (Ember Market)", index) == site_key("ember_market", index)
    assert site_key("Kitchen", index) != site_key("Ember Market", index)
    assert site_key("Salt Pier", index) == "saltpier"


def test_belongs_at_site_is_containment_not_exact_match():
    index = build_location_index([
        {"id": "apartment", "name": "The Apartment", "parent": ""},
        {"id": "kitchen", "name": "Kitchen", "parent": "The Apartment"},
        {"id": "living-room", "name": "Living Room", "parent": "The Apartment"},
    ])
    assert belongs_at_site("Living Room", "Kitchen", index)
    assert belongs_at_site("The Apartment", "Kitchen", index)
    assert belongs_at_site("Kitchen", "The Apartment", index)
    assert not belongs_at_site("Ash Flats", "Kitchen", index)


def test_get_location_parent_map_from_db(tmp_path, monkeypatch):
    db_path = tmp_path / "loc.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    kitchen_id = create_entity("Kitchen", "location", world_id="test")
    set_attribute(kitchen_id, "location.parent", "Jack and Kim's Apartment", "text", source="system")
    parent_map = get_location_parent_map(world_id="test")
    assert parent_map.get("kitchen") == "Jack and Kim's Apartment"


def test_lane_r_appends_off_scene_location():
    state = _mock_state(
        characters={
            "jack": {"name": "Jack Doyle", "appearance": "Tall, loud."},
            "kim": {"name": "Kim Pine", "appearance": "Bass player."},
        }
    )
    context = {
        "state_manager": state,
        "world": "test",
        "characters": [{"name": "Jack Doyle", "character_id": "jack"}],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    roster_locs = {"Kim Pine": "Living Room", "kim pine": "Living Room"}

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "engine.referenced_entities.build_roster_location_map",
            lambda _state, _context=None: roster_locs,
        )
        block, debug = build_referenced_entities_block(context, "Jack dials Kim on his phone.")
    assert "Kim Pine" in block
    assert "at Living Room" in block
    assert debug["selected_count"] >= 1


def test_lane_r_skips_current_scene_location():
    state = _mock_state(
        characters={
            "jack": {"name": "Jack Doyle", "appearance": "Tall."},
            "kim": {"name": "Kim Pine", "appearance": "Drummer."},
        },
    )
    state.locations = [{"name": "Jack and Kim's apartment", "description": "Their place."}]
    state.referenced_entity_index = __import__(
        "engine.referenced_entities", fromlist=["ReferencedEntityIndex"]
    ).ReferencedEntityIndex.build(state)
    context = {
        "state_manager": state,
        "world": "test",
        "scene": "Jack and Kim's apartment",
        "characters": [{"name": "Kim Pine", "character_id": "kim"}],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(context, "Jack and Kim's apartment morning.")
    assert "Jack and Kim's apartment" not in block
    assert "[location]" not in block
