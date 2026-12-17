"""Spatial context: session_snapshot grouping and Lane R location suffixes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.location import (
    belongs_at_site,
    build_location_index,
    build_session_snapshot_text,
    collect_scene_character_locations,
    commit_scene_move,
    format_location_display,
    location_index_from_context,
    off_scene_location_clause,
    register_session_location,
    scene_display_from_context,
    site_key,
)
from engine.location.narrator_scene import apply_narrator_scene_update
from engine.memory_store import (
    create_entity,
    ensure_schema,
    get_location_parent_map,
    set_attribute,
)
from engine.referenced_entities import build_referenced_entities_block
from tests.helpers.mock_state import mock_state as _mock_state


def test_session_snapshot_simple_when_no_character_locations():
    text = build_session_snapshot_text(
        "Market square",
        [{"name": "Jordan"}, {"name": "Ren"}],
        {},
        {},
    )
    assert text == "# WHERE THIS BEAT OPENED\nMarket square"


def test_session_snapshot_single_shared_room():
    text = build_session_snapshot_text(
        "Apartment",
        [{"name": "Jordan"}, {"name": "Ren"}],
        {"Jordan": "Kitchen", "Ren": "Kitchen"},
        {},
    )
    assert text == "# WHERE THIS BEAT OPENED\nKitchen"


def test_session_snapshot_multi_room_shared_parent():
    text = build_session_snapshot_text(
        "Jordan and Ren's Apartment",
        [{"name": "Jordan Reed"}, {"name": "Ren Carver"}],
        {"Jordan Reed": "Kitchen", "Ren Carver": "Living Room"},
        {"kitchen": "Jordan and Ren's Apartment", "living room": "Jordan and Ren's Apartment"},
    )
    assert "Active Location: Jordan and Ren's Apartment" in text
    assert "- Jordan Reed is currently in the Kitchen." in text
    assert "- Ren Carver is currently in the Living Room." in text


def test_session_snapshot_multi_room_without_parent_map():
    text = build_session_snapshot_text(
        "Downtown",
        [{"name": "Jordan"}, {"name": "Ren"}],
        {"Jordan": "Crossing Gate", "Ren": "Apartment"},
        {},
    )
    assert "Active Location: Downtown" in text
    assert "Crossing Gate" in text
    assert "Apartment" in text


def test_collect_scene_character_locations():
    locs = collect_scene_character_locations(
        [{"name": "Jordan"}, {"name": "Ren"}],
        {"Jordan": 1, "Ren": 2},
        {1: {"location.current": "Kitchen"}, 2: {"status.mood": "tired"}},
    )
    assert locs == {"Jordan": "Kitchen"}


def test_off_scene_location_clause():
    assert "at Crossing Gate" in off_scene_location_clause("Crossing Gate")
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


def test_format_location_display_joins_parent_and_room():
    index = build_location_index([
        {"id": "apartment", "name": "Jordan and Ren's Apartment", "parent": ""},
        {"id": "kitchen", "name": "Kitchen", "parent": "Jordan and Ren's Apartment"},
        {"id": "gate", "name": "Crossing Gate", "parent": ""},
    ])
    assert format_location_display("Kitchen", index) == "Jordan and Ren's Apartment, Kitchen"
    assert format_location_display("Crossing Gate", index) == "Crossing Gate"
    assert format_location_display("Salt Pier", index) == "Salt Pier"


def test_get_location_parent_map_from_db(tmp_path, monkeypatch):
    db_path = tmp_path / "loc.db"
    monkeypatch.setattr("engine.memory_store.DB_PATH", db_path)
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    kitchen_id = create_entity("Kitchen", "location", world_id="test")
    set_attribute(kitchen_id, "location.parent", "Jordan and Ren's Apartment", "text", source="system")
    parent_map = get_location_parent_map(world_id="test")
    assert parent_map.get("kitchen") == "Jordan and Ren's Apartment"


def test_lane_r_appends_off_scene_location():
    state = _mock_state(
        characters={
            "jack": {"name": "Jordan Reed", "appearance": "Tall, loud."},
            "kim": {"name": "Ren Carver", "appearance": "Bass player."},
        }
    )
    context = {
        "state_manager": state,
        "world": "test",
        "characters": [{"name": "Jordan Reed", "character_id": "jack"}],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    roster_locs = {"Ren Carver": "Living Room", "ren carver": "Living Room"}

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "engine.referenced_entities.build_roster_location_map",
            lambda _state, _context=None: roster_locs,
        )
        block, debug = build_referenced_entities_block(context, "Jordan dials Ren Carver on his phone.")
    assert "Ren Carver" in block
    assert "at Living Room" in block
    assert debug["selected_count"] >= 1


def test_lane_r_skips_current_scene_location():
    state = _mock_state(
        characters={
            "jack": {"name": "Jordan Reed", "appearance": "Tall."},
            "kim": {"name": "Ren Carver", "appearance": "Drummer."},
        },
    )
    state.locations = [{"name": "Jordan and Ren's apartment", "description": "Their place."}]
    state.referenced_entity_index = __import__(
        "engine.referenced_entities", fromlist=["ReferencedEntityIndex"]
    ).ReferencedEntityIndex.build(state)
    context = {
        "state_manager": state,
        "world": "test",
        "scene": "Jordan and Ren's apartment",
        "characters": [{"name": "Ren Carver", "character_id": "kim"}],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(context, "Jordan and Ren's apartment morning.")
    assert "Jordan and Ren's apartment" not in block
    assert "[location]" not in block


def test_player_line_does_not_move_the_scene():
    from engine.location import resolve_turn_scene_move
    from engine.presence.preflight import run_travel_occupancy_cycle

    context = {
        "scene": "Lee's Palace",
        "turn_count": 4,
        "user_character": "Mira Ashford",
        "characters": [
            {"name": "Mira Ashford", "location": {"current": "Lee's Palace"}},
            {"name": "Ren Carver", "character_id": "ren_carver"},
            {"name": "Toll Clerk", "character_id": "toll_clerk"},
        ],
    }
    for line in (
        "I watch until he's gone, then turn and head home.",
        "Up the stairs, case off my shoulder.",
        "I stop walking in the middle of the sidewalk.",
        "Beat, mostly to himself as he heads for the streetcar.",
        "Heads for the door, then stops with his hand on it.",
    ):
        cycle = run_travel_occupancy_cycle(context, user_input=line, run_tier_a=True)
        resolved = resolve_turn_scene_move(context, user_input=line)
        assert cycle.get("loc_info") is None
        assert resolved["winner"] is None
        assert context["scene"] == "Lee's Palace"
        assert [c["name"] for c in context["characters"]] == [
            "Mira Ashford",
            "Ren Carver",
            "Toll Clerk",
        ]


def test_kitchen_tag_commits_without_a_cue():
    context = {
        "scene": "House",
        "characters": [{"name": "Jordan", "location": {"current": "House"}}],
        "session_locations": [],
    }
    out = apply_narrator_scene_update(context, label="Kitchen", diagnostics={})
    assert out and not out.get("skipped")
    assert context["scene"] == "Kitchen"
    assert scene_display_from_context(context) == "House, Kitchen"
    bath = apply_narrator_scene_update(context, label="Bathroom", diagnostics={})
    assert bath and bath.get("skipped")
    assert context["scene"] == "Kitchen"


def test_commit_scene_move_noops_when_already_there():
    context = {
        "scene": "Burger joint",
        "user_character": "Jordan",
        "characters": [{"name": "Jordan", "location": {"current": "Burger joint"}}],
    }
    assert commit_scene_move(context, "Burger joint") is None
    assert commit_scene_move(context, "Bathroom")["label"] == "Bathroom"
    assert context["scene"] == "Bathroom"
    assert context["characters"][0]["location"]["current"] == "Bathroom"


def test_bathroom_nests_under_current_scene():
    context = {"scene": "Burger joint", "session_locations": []}
    node = register_session_location(context, "bathroom")
    assert node is not None
    assert node["name"] == "Bathroom"
    assert node["parent"] == "Burger joint"
    assert format_location_display("Bathroom", location_index_from_context(context)) == "Burger joint, Bathroom"


def test_diner_is_its_own_site():
    context = {"scene": "Jordan and Ren's apartment", "session_locations": []}
    node = register_session_location(context, "burger joint")
    assert node is not None
    assert node["name"] == "Burger joint"
    assert not node.get("parent")


def test_register_session_location_keeps_the_venue_on_the_current_place():
    ctx = {"scene": "Garage", "session_locations": []}
    node = register_session_location(ctx, "The venue")
    assert node is not None
    assert str(node.get("name") or "") == "Garage"
    assert not any(
        "venue" in str(row.get("name") or "").lower()
        for row in ctx.get("session_locations") or []
    )


def test_commit_scene_move_refuses_unregistered_junk():
    context = {
        "scene": "Burger joint",
        "characters": [{"name": "Jordan", "location": {"current": "Burger joint"}}],
    }
    assert commit_scene_move(context, "Long moment") is None
    assert context["scene"] == "Burger joint"


def test_glued_token_does_not_inherit_a_shorter_catalog_place():
    from engine.location import resolve_location_node

    index = build_location_index([
        {"id": "market", "name": "Market", "parent": ""},
        {"id": "hall", "name": "Hall", "parent": ""},
        {"id": "ember_market", "name": "Ember Market", "parent": ""},
    ])
    assert resolve_location_node("marketstall", index) is None
    assert resolve_location_node("hallway", index) is None
    assert resolve_location_node("Market", index)["name"] == "Market"
    assert resolve_location_node("Hall", index)["name"] == "Hall"
    compound = resolve_location_node("Ember Market - back stall", index)
    assert compound is not None
    assert compound["name"] == "Ember Market"
    assert site_key("marketstall", index) == "marketstall"
    assert site_key("marketstall", index) != site_key("Market", index)
    assert site_key("hallway", index) != site_key("Hall", index)
    assert site_key("Ember Market - back stall", index) == site_key("Ember Market", index)


def test_bedroom_tag_nests_under_the_apartment():
    context = {
        "scene": "Jordan and Ren's apartment",
        "characters": [{"name": "Jordan", "location": {"current": "Jordan and Ren's apartment"}}],
        "session_locations": [],
        "state_manager": SimpleNamespace(
            locations=[{"id": "apartment", "name": "Jordan and Ren's apartment", "parent": ""}],
            characters={},
            get_character=lambda ref: None,
        ),
    }
    result = apply_narrator_scene_update(context, label="Bedroom", diagnostics={})
    assert result and not result.get("skipped")
    assert context["scene"] == "Bedroom"
    assert scene_display_from_context(context) == "Jordan and Ren's apartment, Bedroom"
    office = apply_narrator_scene_update(context, label="Office", diagnostics={})
    assert office and not office.get("skipped")
    assert context["scene"] == "Office"
    assert scene_display_from_context(context) == "Jordan and Ren's apartment, Office"
