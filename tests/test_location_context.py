"""Spatial context: session_snapshot grouping and Lane R location suffixes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.location import (
    apply_explicit_location_move,
    belongs_at_site,
    build_location_index,
    build_session_snapshot_text,
    collect_scene_character_locations,
    commit_scene_move,
    extract_explicit_location_label,
    same_location_label,
    format_location_display,
    location_index_from_context,
    off_scene_location_clause,
    player_location_extract_is_actionable,
    register_session_location,
    scene_display_from_context,
    site_key,
    turn_establishes_place,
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


def test_format_location_display_joins_parent_and_room():
    index = build_location_index([
        {"id": "apartment", "name": "Jack and Kim's Apartment", "parent": ""},
        {"id": "kitchen", "name": "Kitchen", "parent": "Jack and Kim's Apartment"},
        {"id": "gate", "name": "Crossing Gate", "parent": ""},
    ])
    assert format_location_display("Kitchen", index) == "Jack and Kim's Apartment, Kitchen"
    assert format_location_display("Crossing Gate", index) == "Crossing Gate"
    assert format_location_display("Salt Pier", index) == "Salt Pier"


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


def test_extract_enter_burger_joint_from_player_action():
    label = extract_explicit_location_label(
        "Whatever you say, man. We're close anyways.\n"
        "*Kim and I enter the burger joint. I know Kim loves burgers.*"
    )
    assert label == "Burger joint"


def test_apply_explicit_location_move_sets_scene_and_player_current():
    context = {
        "scene": "Jack and Kim's apartment",
        "user_character": "Jack Doyle",
        "player_character_id": "jack",
        "characters": [
            {
                "character_id": "jack",
                "name": "Jack Doyle",
                "location": {"current": "Jack and Kim's apartment"},
            }
        ],
        "state_manager": SimpleNamespace(locations=[{"name": "Jack and Kim's apartment"}]),
    }
    result = apply_explicit_location_move(
        context,
        user_input="*Kim and I enter the burger joint.*",
        narration="",
    )
    assert result is not None
    assert result["label"] == "Burger joint"
    assert context["scene"] == "Burger joint"
    assert context["characters"][0]["location"]["current"] == "Burger joint"


def test_apply_explicit_location_move_skips_rooms_and_doors():
    context = {
        "scene": "Burger joint",
        "characters": [{"name": "Jack", "location": {"current": "Burger joint"}}],
    }
    assert apply_explicit_location_move(
        context, user_input="*I go to the bathroom.*", narration=""
    ) is None
    assert context["scene"] == "Burger joint"
    assert apply_explicit_location_move(
        context, user_input="*Jack goes to the door.*", narration=""
    ) is None
    assert context["scene"] == "Burger joint"


def test_habitable_room_updates_scene_bathroom_does_not():
    context = {
        "scene": "My Office",
        "characters": [{"name": "Jack", "location": {"current": "My Office"}}],
        "session_locations": [],
    }
    result = apply_explicit_location_move(
        context, user_input="*Kim and I head to the bedroom.*", narration=""
    )
    assert result is not None
    assert result["label"] == "Bedroom"
    assert context["scene"] == "Bedroom"
    assert scene_display_from_context(context) == "Bedroom"
    bedroom = next(
        r for r in (context.get("session_locations") or [])
        if str(r.get("name") or "").lower() == "bedroom"
    )
    assert not bedroom.get("parent")
    assert apply_explicit_location_move(
        context, user_input="*I go to the bathroom.*", narration=""
    ) is None
    assert context["scene"] == "Bedroom"


def test_house_is_a_site_rooms_are_not():
    context = {
        "scene": "Street",
        "characters": [{"name": "Jack", "location": {"current": "Street"}}],
    }
    result = apply_explicit_location_move(
        context, user_input="*I walk into the house.*", narration=""
    )
    assert result is not None
    assert result["label"] == "House"
    assert context["scene"] == "House"
    kitchen = apply_explicit_location_move(
        context, user_input="*I go to the kitchen.*", narration=""
    )
    assert kitchen is not None
    assert kitchen["label"] == "Kitchen"
    assert context["scene"] == "Kitchen"
    assert scene_display_from_context(context) == "House, Kitchen"
    bedroom = apply_explicit_location_move(
        context, user_input="*I head to the bedroom.*", narration=""
    )
    assert bedroom is not None
    assert bedroom["label"] == "Bedroom"
    assert context["scene"] == "Bedroom"
    assert scene_display_from_context(context) == "House, Bedroom"
    assert apply_explicit_location_move(
        context, user_input="*I go to the bathroom.*", narration=""
    ) is None
    assert context["scene"] == "Bedroom"


def test_commit_scene_move_noops_when_already_there():
    context = {
        "scene": "Burger joint",
        "user_character": "Jack",
        "characters": [{"name": "Jack", "location": {"current": "Burger joint"}}],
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
    context = {"scene": "Jack and Kim's apartment", "session_locations": []}
    node = register_session_location(context, "burger joint")
    assert node is not None
    assert node["name"] == "Burger joint"
    assert not node.get("parent")


def test_go_to_bathroom_is_travel_not_invitation():
    assert extract_explicit_location_label("*I go to the bathroom.*") == "Bathroom"
    assert extract_explicit_location_label(
        "Kim, would you like to go to a restaurant next week?"
    ) is None


def test_get_to_the_venue_is_tier_a_travel():
    ui = "*We finally get to the venue, and I park and prepare for hauling duty.*"
    assert extract_explicit_location_label(ui, {"scene": "Garage", "session_locations": []}) == "Venue"


def test_register_session_location_mints_venue():
    ctx = {"scene": "Garage", "session_locations": []}
    node = register_session_location(ctx, "The venue")
    assert node is not None
    assert "venue" in str(node.get("name") or "").lower()
    assert any("venue" in str(r.get("name") or "").lower() for r in ctx.get("session_locations") or [])


def test_player_location_extract_requires_this_turn_prose():
    ctx = {"scene": "Burger joint"}
    # Discarded draft's door must not relocate a take that never left the diner.
    assert player_location_extract_is_actionable(ctx, "Door", "Noted. Dig in.") is False
    assert player_location_extract_is_actionable(
        ctx, "Bathroom", "*I go to the bathroom.*"
    ) is False
    # Restating the live scene is not a move.
    assert player_location_extract_is_actionable(
        ctx, "Burger joint", "*We enter the burger joint.*"
    ) is False
    assert player_location_extract_is_actionable(
        ctx, "Booth", "Kim sits in the booth and eats."
    ) is False
    assert turn_establishes_place(
        "Kim sits in the booth. The diner fridge hums.", ctx
    ) is None
    assert turn_establishes_place("*I go to the bathroom.*", ctx) is None
    assert turn_establishes_place("*Jack goes to the door.*", ctx) is None
    assert turn_establishes_place("*We walk to the bar.*", ctx) == "Bar"
    assert player_location_extract_is_actionable(
        {"scene": "My Office"},
        "Bedroom",
        "*Kim and I head to the bedroom.*",
    ) is True


def test_player_location_extract_venue_arrival_without_exact_tier_a_label():
    ctx = {"scene": "Garage", "session_locations": []}
    turn = (
        "*We finally get to the venue, and I park.*\n"
        "Kim stares at the garage floor."
    )
    assert player_location_extract_is_actionable(ctx, "Venue", turn) is True


def test_walk_back_to_apartment_is_a_site_move():
    context = {
        "scene": "Burger joint",
        "characters": [{"name": "Jack", "location": {"current": "Burger joint"}}],
    }
    result = apply_explicit_location_move(
        context,
        user_input="Kim and I leave and walk back to the apartment.",
        narration="",
    )
    assert result is not None
    assert result["label"] == "Apartment"
    assert context["scene"] == "Apartment"


def test_signpost_on_the_way_is_not_a_site():
    context = {
        "scene": "Burger joint",
        "characters": [{"name": "Jack", "location": {"current": "Burger joint"}}],
    }
    assert extract_explicit_location_label(
        "They walk to the signpost on the way back.",
        context,
    ) is None
    assert apply_explicit_location_move(
        context,
        user_input="",
        narration="They walk to the signpost on the way back.",
    ) is None
    assert context["scene"] == "Burger joint"


def test_signpost_phrase_still_finds_real_destination():
    context = {
        "scene": "Burger joint",
        "characters": [{"name": "Jack", "location": {"current": "Burger joint"}}],
    }
    prose = "They walk to the signpost on the way back to the apartment."
    assert extract_explicit_location_label(prose, context) == "Apartment"
    result = apply_explicit_location_move(
        context,
        user_input=prose,
        narration="",
    )
    assert result is not None
    assert result["label"] == "Apartment"
    assert context["scene"] == "Apartment"
    assert apply_explicit_location_move(
        context,
        user_input="",
        narration=prose,
    ) is None


def _gate_ctx(**overrides):
    ctx = {
        "scene": "Second Cup",
        "user_character": "Jack",
        "characters": [{"name": "Jack", "location": {"current": "Second Cup"}}],
        "state_manager": SimpleNamespace(
            locations=[
                {"id": "second-cup", "name": "Second Cup", "parent": ""},
                {"id": "apartment", "name": "Apartment", "parent": ""},
                {"id": "gatehouse", "name": "The Gatehouse", "parent": ""},
            ]
        ),
    }
    ctx.update(overrides)
    return ctx


def test_kinetic_flee_verbs_extract_authored_sites():
    ctx = _gate_ctx()
    assert extract_explicit_location_label("*I run to the Gatehouse.*", ctx) == "The Gatehouse"
    assert extract_explicit_location_label("I fled to the apartment.", ctx) == "Apartment"
    assert extract_explicit_location_label("Jack sprints into the Gatehouse.", ctx) == "The Gatehouse"
    assert extract_explicit_location_label("We make for the Gatehouse.", ctx) == "The Gatehouse"
    assert extract_explicit_location_label("I run for it.", ctx) is None


def test_step_into_lane_then_walk_toward_market():
    ctx = {
        "scene": "Crossing Gate",
        "session_locations": [{"id": "ember", "name": "Ember Market", "parent": ""}],
    }
    prose = (
        "I step into the lane and start walking toward Ember Market without waiting "
        "for permission, then stop without turning fully back."
    )
    assert extract_explicit_location_label(prose, ctx) == "Ember Market"
    assert apply_explicit_location_move(ctx, user_input=prose, narration="")["label"] == "Ember Market"


def test_walk_toward_ledger_without_running_clause():
    ctx = {
        "scene": "Ember Market",
        "session_locations": [{"id": "ledger", "name": "Ledger Row", "parent": ""}],
    }
    prose = (
        "The debt board on Ledger Row catches me against my will. "
        "I walk toward the Ledger without running, because running is confession."
    )
    label = extract_explicit_location_label(prose, ctx)
    assert label == "Ledger" or label == "Ledger Row"
    move = apply_explicit_location_move(ctx, user_input=prose, narration="")
    assert move is not None
    assert "running" not in (move.get("label") or "").lower()

    ctx = {
        "scene": "Ember Market",
        "session_locations": [{"id": "ember", "name": "Ember Market", "parent": ""}],
    }
    user = (
        "First cart I touch sells apricots that bounce like stones. I don't buy. I "
        "circle once, let a kid with tin cups thread past me, and watch who watches "
        "me back. A vendor with honest wrinkles gets my elbow on the board — not yet "
        "a purchase, just presence."
    )
    narr = (
        "The apricot vendor does not flinch when Jordan's elbow settles on the board. "
        "A gray sash takes a slow, heavy step into the lane."
    )
    assert apply_explicit_location_move(ctx, user_input=user, narration=narr) is None
    assert ctx["scene"] == "Ember Market"
    from engine.location.resolve import resolve_turn_scene_move

    resolved = resolve_turn_scene_move(ctx, user_input=user, narration=narr)
    winner = (resolved.get("winner") or {}) if isinstance(resolved, dict) else {}
    assert winner.get("source") != "player_travel" or winner.get("label") != "Lane"


def test_lane_path_alley_are_waypoints_not_sites():
    ctx = {"scene": "Ember Market", "session_locations": []}
    assert extract_explicit_location_label("I walk into the lane.", ctx) is None
    assert extract_explicit_location_label("I head down the path.", ctx) is None
    assert extract_explicit_location_label("We slip into the alley.", ctx) is None


def test_departure_verbs_extract_named_site_past_the_door():
    prose = (
        "*Once I'm finished with my morning routine, which includes eating breakfast, "
        "getting dressed and whatnot, I head out the door and start my trek to the hospital.*"
    )
    assert extract_explicit_location_label(prose) == "Hospital"
    assert extract_explicit_location_label("I leave for the hospital.") == "Hospital"
    assert extract_explicit_location_label("I head out to the hospital.") == "Hospital"
    assert extract_explicit_location_label("I make my way to the hospital.") == "Hospital"
    kitchen = {
        "scene": "Kitchen",
        "characters": [{"name": "Jack", "location": {"current": "Kitchen"}}],
        "session_locations": [
            {"id": "apartment", "name": "Jack and Kim's apartment", "parent": ""},
            {"id": "kitchen", "name": "Kitchen", "parent": "Jack and Kim's apartment"},
        ],
        "state_manager": SimpleNamespace(
            locations=[
                {"id": "apartment", "name": "Jack and Kim's apartment", "parent": ""},
                {"id": "kitchen", "name": "Kitchen", "parent": "Jack and Kim's apartment"},
            ]
        ),
    }
    result = apply_explicit_location_move(kitchen, user_input=prose, narration="")
    assert result is not None
    assert result["label"] == "Hospital"
    assert kitchen["scene"] == "Hospital"


def test_run_to_gatehouse_commits_a_site_change():
    ctx = _gate_ctx()
    result = apply_explicit_location_move(
        ctx, user_input="*I run to the Gatehouse.*", narration=""
    )
    assert result is not None
    assert result["label"] == "The Gatehouse"
    assert ctx["scene"] == "The Gatehouse"
    assert ctx["characters"][0]["location"]["current"] == "The Gatehouse"


def test_head_in_idiom_does_not_change_scene():
    context = {
        "scene": "Jack and Kim's apartment",
        "characters": [{"name": "Jack", "location": {"current": "Jack and Kim's apartment"}}],
        "state_manager": SimpleNamespace(locations=[{"name": "Jack and Kim's apartment"}]),
    }
    prose = "*shaking my head in rebellion*"
    assert extract_explicit_location_label(prose) is None
    assert apply_explicit_location_move(context, user_input=prose, narration="") is None
    assert context["scene"] == "Jack and Kim's apartment"
    assert extract_explicit_location_label("She arrived in disbelief.") is None
    assert extract_explicit_location_label(
        "Then you're walking in first, and I'm the shadow half a step behind."
    ) is None
    assert extract_explicit_location_label("I go to Costco.") == "Costco"
    assert extract_explicit_location_label("I walk into the hospital.") == "Hospital"
    vault = extract_explicit_location_label(
        "Elara walks into The Vault and seals the heavy door behind her."
    )
    assert vault == "Vault"
    assert same_location_label(vault, "The Vault")
    assert extract_explicit_location_label("The Vault is cold tonight.") is None
    assert (
        extract_explicit_location_label("I walk to Jack and Kim's apartment.")
        == "Jack and Kim's apartment"
    )


def test_tilt_head_toward_her_is_not_a_place():
    ui = (
        '*I don\'t look away from the stage, just tilt my head toward her a little.* '
        '"This it, or does it get better?"'
    )
    assert extract_explicit_location_label(ui) is None
    assert turn_establishes_place(ui, {"scene": "Bar"}) is None
    from engine.location.session import _label_is_acceptable_destination

    assert _label_is_acceptable_destination("Her a little", {}) is False
    assert extract_explicit_location_label("I head toward Cameron House.") == "Cameron House"


def test_metaphor_scotts_mess_is_not_a_place():
    from engine.location.travel import cue_player_site_relocation

    ui = (
        '*I flick the high beams on.* "Tonight\'s different — we\'re walking into '
        'Scott\'s mess together."'
    )
    assert extract_explicit_location_label(ui) is None
    assert turn_establishes_place(ui, {"scene": "Driveway"}) is None
    ctx = {
        "scene": "Driveway",
        "characters": [{"name": "Jack", "location": {"current": "Driveway"}}],
        "state_manager": SimpleNamespace(locations=[{"name": "Driveway"}], characters={}),
    }
    cue = cue_player_site_relocation(ctx, user_input=ui)
    assert cue is None or cue.get("named_cue") is False
    assert ctx["scene"] == "Driveway"
    if cue:
        assert cue.get("commit") is False
        assert ctx["scene"] == "Driveway"


def test_presence_framed_chaos_theatre_cues_named_site_move():
    """Uncued named arrival: catalog site + presence frame → SITE MOVE cue, no commit."""
    from engine.location.travel import (
        cue_player_site_relocation,
        extract_presence_framed_site_label,
    )

    locations = [
        {"id": "driveway", "name": "Driveway", "parent": ""},
        {"id": "chaos-theatre", "name": "Chaos Theatre", "parent": ""},
        {"id": "cameron-house", "name": "Cameron House", "parent": ""},
    ]
    ctx = {
        "scene": "Driveway",
        "state_manager": SimpleNamespace(locations=locations, characters={}),
        "session_locations": [],
    }
    ui = (
        "*We're under the Chaos Theatre marquee now — neon, brick, side door, cold.* "
        '"Kim, Chaos Theatre. Not the driveway. We are here. Commit it."'
    )
    assert extract_explicit_location_label(ui, ctx) is None
    assert extract_presence_framed_site_label(ui, ctx) == "Chaos Theatre"
    cue = cue_player_site_relocation(ctx, user_input=ui)
    assert cue is not None
    assert cue.get("named_cue") is True
    assert cue.get("presence_framed") is True
    assert cue.get("commit") is False
    assert cue.get("label") == "Chaos Theatre"
    assert ctx.get("_soft_travel_label") == "Chaos Theatre"
    assert ctx.get("_pending_site_cue") == "Chaos Theatre"
    assert ctx["scene"] == "Driveway"


def test_presence_framed_on_the_rim_cues_caldera():
    """We're on the X now — presence frame must accept 'on', not only at/in/under."""
    from engine.location.travel import (
        cue_player_site_relocation,
        extract_presence_framed_site_label,
    )

    locations = [
        {"id": "crossing_gate", "name": "Crossing Gate", "parent": ""},
        {"id": "caldera_rim", "name": "Caldera Rim", "parent": ""},
    ]
    ctx = {
        "scene": "Crossing Gate",
        "state_manager": SimpleNamespace(locations=locations, characters={}),
        "session_locations": [],
    }
    ui = (
        "*We're on the Caldera Rim now — wind stripping the filters.* "
        '"Caldera Rim. Not the market. Commit it."'
    )
    assert extract_presence_framed_site_label(ui, ctx) == "Caldera Rim"
    cue = cue_player_site_relocation(ctx, user_input=ui)
    assert cue and cue.get("label") == "Caldera Rim"
    assert cue.get("presence_framed") is True
    assert ctx["scene"] == "Crossing Gate"


def test_bare_club_reuses_live_music_venue():
    """Walk into a club at Sonic should stay put, not mint Club."""
    from engine.location.travel import (
        cue_player_site_relocation,
        reuse_generic_site,
        turn_establishes_place,
    )

    locations = [
        {"id": "sonic-and-knuckles", "name": "Sonic & Knuckles", "parent": ""},
        {"id": "lee-palace", "name": "Lee's Palace", "parent": ""},
    ]
    ctx = {
        "scene": "Sonic & Knuckles",
        "state_manager": SimpleNamespace(locations=locations, characters={}),
        "session_locations": {"Sonic & Knuckles": {"name": "Sonic & Knuckles"}},
    }
    assert reuse_generic_site("Club", ctx) == "Sonic & Knuckles"
    assert turn_establishes_place('*I walk into a club.* "Same sticky floor."', ctx) is None
    assert cue_player_site_relocation(
        ctx, user_input='*I walk into a club.* "Same sticky floor."'
    ) is None
    assert ctx["scene"] == "Sonic & Knuckles"


def test_talk_about_named_site_does_not_presence_cue():
    from engine.location.travel import (
        cue_player_site_relocation,
        extract_presence_framed_site_label,
    )

    locations = [
        {"id": "driveway", "name": "Driveway", "parent": ""},
        {"id": "chaos-theatre", "name": "Chaos Theatre", "parent": ""},
    ]
    ctx = {
        "scene": "Driveway",
        "state_manager": SimpleNamespace(locations=locations, characters={}),
    }
    ui = 'Kim, what\'s the deal with Scott? He said Chaos Theatre tonight.'
    assert extract_presence_framed_site_label(ui, ctx) is None
    assert cue_player_site_relocation(ctx, user_input=ui) is None
    assert ctx["scene"] == "Driveway"


def test_metaphor_and_purpose_clause_are_not_locations():
    context = {
        "scene": "Jack and Kim's apartment",
        "characters": [{"name": "Jack", "location": {"current": "Jack and Kim's apartment"}}],
        "state_manager": SimpleNamespace(locations=[{"name": "Jack and Kim's apartment"}]),
    }
    assert extract_explicit_location_label("They slipped into a long moment.") is None
    assert apply_explicit_location_move(
        context, user_input="They slipped into a long moment.", narration=""
    ) is None
    assert context["scene"] == "Jack and Kim's apartment"
    assert extract_explicit_location_label(
        "I go to drown out the sound of his inevitable clinical efficiency."
    ) is None
    assert apply_explicit_location_move(
        context,
        user_input="I go to drown out the sound of his inevitable clinical efficiency.",
        narration="",
    ) is None
    assert context["scene"] == "Jack and Kim's apartment"


def test_commit_scene_move_refuses_unregistered_junk():
    context = {
        "scene": "Burger joint",
        "characters": [{"name": "Jack", "location": {"current": "Burger joint"}}],
    }
    assert commit_scene_move(context, "Long moment") is None
    assert context["scene"] == "Burger joint"
    assert commit_scene_move(
        context, "Drown out the sound of his inevitable clinical efficiency"
    ) is None
    assert context["scene"] == "Burger joint"


def test_bedroom_nests_under_apartment_on_hud():
    context = {
        "scene": "Jack and Kim's apartment",
        "characters": [{"name": "Jack", "location": {"current": "Jack and Kim's apartment"}}],
        "session_locations": [],
        "state_manager": SimpleNamespace(
            locations=[{"id": "apartment", "name": "Jack and Kim's apartment", "parent": ""}]
        ),
    }
    result = apply_explicit_location_move(
        context, user_input="*Kim and I head to the bedroom.*", narration=""
    )
    assert result is not None
    assert result["label"] == "Bedroom"
    assert context["scene"] == "Bedroom"
    assert scene_display_from_context(context) == "Jack and Kim's apartment, Bedroom"


def test_sibling_rooms_share_apartment_parent():
    context = {
        "scene": "Jack and Kim's apartment",
        "characters": [{"name": "Jack", "location": {"current": "Jack and Kim's apartment"}}],
        "session_locations": [],
        "state_manager": SimpleNamespace(
            locations=[{"id": "apartment", "name": "Jack and Kim's apartment", "parent": ""}]
        ),
    }
    office = apply_explicit_location_move(
        context, user_input="*I go to the office.*", narration=""
    )
    assert office is not None
    assert office["label"] == "Office"
    assert scene_display_from_context(context) == "Jack and Kim's apartment, Office"
    bedroom = apply_explicit_location_move(
        context, user_input="*I head to the bedroom.*", narration=""
    )
    assert bedroom is not None
    assert bedroom["label"] == "Bedroom"
    assert scene_display_from_context(context) == "Jack and Kim's apartment, Bedroom"


def test_short_proper_noun_site_mints_via_travel_regex():
    assert extract_explicit_location_label("I go to Costco.") == "Costco"
    assert extract_explicit_location_label("We head to the hardware store.") == "Hardware store"


def test_negated_travel_does_not_extract_hardware_store():
    text = (
        "Even if we didn't go to the hardware store, today was a good morning."
    )
    assert extract_explicit_location_label(text) is None


def test_player_cafe_travel_reuses_second_cup_instead_of_minting():
    ctx = {
        "scene": "Second Cup",
        "characters": [{"name": "Jack", "location": {"current": "Second Cup"}}],
        "state_manager": SimpleNamespace(
            locations=[{"name": "Second Cup"}],
            characters={},
        ),
        "session_locations": [{"name": "Second Cup"}],
    }
    assert apply_explicit_location_move(
        ctx, user_input="*I walk into a cafe.*", narration=""
    ) is None
    assert ctx["scene"] == "Second Cup"

    ctx["scene"] = "Driveway"
    ctx["characters"] = [{"name": "Jack", "location": {"current": "Driveway"}}]
    move = apply_explicit_location_move(
        ctx, user_input="*I walk into a cafe.*", narration=""
    )
    assert move is not None
    assert move.get("reused") is True
    assert move["label"] == "Second Cup"
    assert ctx["scene"] == "Second Cup"


def test_player_travel_attaches_named_roster_character():
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene
    from engine.location.travel import cue_player_site_relocation

    class _CastSM:
        def __init__(self):
            self.locations = [{"name": "Cameron House"}, {"name": "Driveway"}]
            self.characters = {
                "scott_pilgrim": {
                    "character_id": "scott_pilgrim",
                    "name": "Scott Pilgrim",
                }
            }
            self.world_name = "test"

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ui = "*I walk into Cameron House where Scott is waiting.*"
    ctx = {
        "scene": "Driveway",
        "user_character": "Jack Doyle",
        "_turn_user_input": ui,
        "characters": [
            {"name": "Jack Doyle", "location": {"current": "Driveway"}, "state": {}}
        ],
        "state_manager": _CastSM(),
        "session_locations": [{"name": "Driveway"}, {"name": "Cameron House"}],
        "systems": {"encounters": True},
        "_narrator_site_move_cued": True,
    }
    cue = cue_player_site_relocation(ctx, user_input=ui)
    assert cue is not None
    assert cue.get("cued") is True
    assert cue.get("commit") is False
    assert ctx["scene"] == "Driveway"
    assert cue["label"] == "Cameron House"
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="<scene_update>Cameron House</scene_update>",
        diagnostics=diag,
    )
    assert ctx["scene"] == "Cameron House"
    assert "Scott Pilgrim" in [c["name"] for c in ctx["characters"]]
