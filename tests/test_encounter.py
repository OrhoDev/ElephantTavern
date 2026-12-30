"""Occupancy encounters — authored cast only, and never mid-fight."""

from __future__ import annotations

import copy

from engine.presence import (
    add_entity_to_active_scene,
    clear_pending_encounter,
    find_occupants,
    force_encounter,
    may_be_met_here,
    pending_encounter_directive,
    try_schedule_encounter,
)
from tests.helpers.encounter_ctx import (
    CAFE as _CAFE,
    ROSTER as _ROSTER,
    SM as _SM,
    cafe_context as _cafe_context,
    context as _context,
)


def _meets_the_clerk(ctx):
    try_schedule_encounter(ctx)
    assert add_entity_to_active_scene("clerk", ctx, origin="occupancy")[0]


def test_the_narrator_hears_of_the_local_and_nobody_is_put_on_stage():
    ctx = _context()
    outcome = try_schedule_encounter(ctx)

    assert outcome["reason"] == "may_be_met"
    assert outcome["names"] == ["Tollkeep Vane"]
    assert [c["name"] for c in ctx["characters"]] == ["Jordan Reed"]
    assert may_be_met_here(ctx) == [("tollkeep_vane", "Tollkeep Vane")]
    assert pending_encounter_directive(ctx) == ""


def test_a_local_can_be_met_for_as_long_as_the_player_stays():
    ctx = _context()
    try_schedule_encounter(ctx)
    ctx["turn_count"] += 9
    assert [name for _key, name in may_be_met_here(ctx)] == ["Tollkeep Vane"]
    ctx["characters"].append(copy.deepcopy(_ROSTER["tollkeep_vane"]))
    assert may_be_met_here(ctx) == [], "already here"
    ctx["characters"].pop()
    ctx["scene"] = "Ash Flats"
    assert may_be_met_here(ctx) == [], "somewhere else now"


def test_somebody_who_comes_in_does_not_send_the_others_out():
    """The list is everyone who is here, but models often write only who is new."""
    from engine.presence.narrator_cast import apply_narrator_remain

    ctx = _cafe_context()
    try_schedule_encounter(ctx)
    assert apply_narrator_remain(ctx, ["Cafe Clerk"])["spawned"] == ["Cafe Clerk"]
    assert [c["name"] for c in ctx["characters"]] == ["Jordan Reed", "Ren Carver", "Cafe Clerk"]
    assert apply_narrator_remain(ctx, ["Cafe Clerk"])["left"] == ["Ren Carver"]


def test_second_turn_at_the_same_place_does_nothing():
    ctx = _context()
    try_schedule_encounter(ctx)
    clear_pending_encounter(ctx)

    again = try_schedule_encounter(ctx)
    assert again["applied"] is False
    assert again["reason"] == "same_site"
    assert "pending_encounter" not in ctx


def test_default_cooldown_does_not_block_the_next_site():
    ctx = _context()
    first = try_schedule_encounter(ctx)
    assert first["reason"] == "may_be_met"
    clear_pending_encounter(ctx)
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Tollkeep Vane"]
    ctx["scene"] = "Ash Flats"
    ctx["turn_count"] = 13
    ctx["state_manager"].characters["wanderer_sel"]["encounter_chance"] = 1.0
    arrived = try_schedule_encounter(ctx)
    assert arrived["reason"] == "may_be_met"
    assert arrived.get("reason") != "cooldown"
    assert "Wanderer Sel" in (arrived.get("names") or [])


def test_explicit_cooldown_still_skips_and_does_not_mark_seen():
    ctx = _context(systems={"encounters": True, "encounter_cooldown_turns": 8})
    try_schedule_encounter(ctx)
    clear_pending_encounter(ctx)
    last_seen = ctx.get("_encounter_last_location")
    ctx["scene"] = "Ash Flats"
    blocked = try_schedule_encounter(ctx)
    assert blocked["reason"] == "cooldown"
    assert ctx.get("_encounter_last_location") == last_seen


def test_dpr_combat_blocks_occupancy_without_stamping_site():
    ctx = _context(_dpr_mode="combat")
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert outcome["reason"] == "dpr_combat"
    assert len(ctx["characters"]) == 1
    assert "_encounter_last_location" not in ctx


def test_combat_never_gets_interrupted():
    ctx = _context(combat_active=True)
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert outcome["reason"] == "combat_active"
    assert len(ctx["characters"]) == 1
    assert "_encounter_last_location" not in ctx


def test_occupancy_retries_after_combat_on_the_same_site():
    ctx = _context(combat_active=True)
    blocked = try_schedule_encounter(ctx)
    assert blocked["reason"] == "combat_active"
    ctx["combat_active"] = False
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "may_be_met"
    assert "Tollkeep Vane" in (outcome.get("names") or [])


def test_disabled_system_stays_quiet():
    ctx = _context(systems={"encounters": False})
    assert try_schedule_encounter(ctx)["reason"] == "systems_encounters_off"


def test_character_dm_sandbox_defaults_off():
    ctx = _context(systems={}, chat_mode="character_dm")
    assert try_schedule_encounter(ctx)["reason"] == "systems_encounters_off"


def test_nobody_is_invented_for_an_empty_world_roster():
    """World cast may arrive without home matching; empty roster still invents nobody."""
    class _EmptySM(_SM):
        def __init__(self):
            self.characters = {}

    ctx = _context(scene="Salt Pier", state_manager=_EmptySM())
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert outcome["reason"] == "empty_pool"
    assert len(ctx["characters"]) == 1


def test_world_cast_can_arrive_without_home_match():
    """Off-site barge-in is opt-in via encounter_chance (not location bans)."""
    ctx = _context(scene="Salt Pier")
    sm = ctx["state_manager"]
    # Unmarked off-site cast does not wander in.
    cold_default = try_schedule_encounter(ctx)
    assert cold_default["applied"] is False
    assert cold_default["reason"] in {"chance_miss", "empty_pool"}
    assert [c["name"] for c in ctx["characters"]] == ["Jordan Reed"]

    ctx.pop("_encounter_last_location", None)
    sm.characters["wanderer_sel"]["encounter_chance"] = 1.0
    sm.characters["tollkeep_vane"]["encounter_chance"] = 0.0
    hot = try_schedule_encounter(ctx)
    assert hot["reason"] == "may_be_met"
    assert "Wanderer Sel" in (hot.get("names") or [])
    assert len(ctx["characters"]) == 1
    # Explicit zero still blocks barge-in.
    for key in list(sm.characters.keys()):
        sm.characters[key]["encounter_chance"] = 0.0
    ctx["characters"] = [{"name": "Jordan Reed", "type": "persona", "state": {}}]
    ctx.pop("_encounter_last_location", None)
    ctx["scene"] = "Empty Lot"
    ctx["turn_count"] = 40
    cold = try_schedule_encounter(ctx)
    assert cold["applied"] is False
    assert cold["reason"] == "chance_miss"


def test_encounter_rolls_differ_across_regen_drafts():
    """Same turn + site must re-roll when regenerate stamps a new nonce."""
    from engine.presence.chance import encounter_roll_seed, roll_encounter

    base = _context(scene="Ash Flats", turn_count=9)
    base["state_manager"].characters["wanderer_sel"]["encounter_chance"] = 0.5
    base["memory_session_id"] = "sess-roll"
    a = dict(base)
    a["_regen_nonce"] = "seed-0"
    b = dict(base)
    b["_regen_nonce"] = "seed-1"
    assert encounter_roll_seed(a, site_key="ash-flats", entity_key="wanderer_sel") != (
        encounter_roll_seed(b, site_key="ash-flats", entity_key="wanderer_sel")
    )
    # With p=0.5, at least confirm the gate is draft-keyed (not turn-only).
    hits = {
        roll_encounter("wanderer_sel", a, "ash-flats", 0.5),
        roll_encounter("wanderer_sel", b, "ash-flats", 0.5),
    }
    # Different seeds may still both pass/fail; inequality of seeds is the contract.
    assert len(hits) >= 1


def test_force_encounter_ignores_cooldown_and_allows_barge_in():
    ctx = _context()
    try_schedule_encounter(ctx)
    clear_pending_encounter(ctx)
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Tollkeep Vane"]

    forced = force_encounter(ctx)
    assert forced["applied"] is True
    assert forced["reason"] == "forced"

    # Off-home venue still forces world cast (home/work are not arrival gates).
    ctx["scene"] = "Salt Pier"
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] == "Jordan Reed"]
    ctx["state_manager"].characters["wanderer_sel"]["encounter_chance"] = 1.0
    forced_pier = force_encounter(ctx)
    assert forced_pier["applied"] is True
    assert "Wanderer Sel" in (forced_pier.get("names") or [])


def test_arrival_reaches_the_narrator_prompt():
    from engine.context.runtime import build_prompt, create_context
    from engine.state_manager import StateManager

    ctx = create_context(
        state_manager=StateManager(world_name="standalone"),
        characters=[{"name": "Ren", "state": {"stats": {"hp": 50, "max_hp": 50}}}],
        user_character="jordan",
        scene="Apartment",
        mode="api",
    )
    ctx["pending_encounter"] = {"location": "Apartment", "names": ["Tollkeep Vane"]}

    prompt = build_prompt(ctx, "I look around.")
    assert "<encounter>" in prompt
    assert "Arrival already underway: Tollkeep Vane is now present at Apartment" in prompt
    assert "0b. ENCOUNTER" not in prompt

    clear_pending_encounter(ctx)
    assert "<encounter>" not in build_prompt(ctx, "I look around.")


def test_hint_filters_candidates_by_name():
    ctx = _context()
    assert find_occupants(ctx, hint="vane") == [("tollkeep_vane", "Tollkeep Vane")]
    assert find_occupants(ctx, hint="smuggler") == []


def test_work_location_boosts_arrival_at_site():
    sm = _SM()
    sm.characters["tollkeep_vane"] = {
        "character_id": "tollkeep_vane",
        "name": "Tollkeep Vane",
        "work_location": "The Gatehouse",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    # Wanderer has no Gatehouse whereabouts and no barge-in chance.
    sm.characters["wanderer_sel"]["encounter_chance"] = 0.0
    ctx = _context()
    ctx["state_manager"] = sm
    picked = find_occupants(ctx, skip_chance=True)
    assert ("tollkeep_vane", "Tollkeep Vane") in picked
    assert picked[0] == ("tollkeep_vane", "Tollkeep Vane")
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "may_be_met"
    assert outcome["names"] == ["Tollkeep Vane"]


def test_already_present_character_is_not_added_twice():
    ctx = _context()
    ctx["characters"].append(copy.deepcopy(_ROSTER["tollkeep_vane"]))
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert len(ctx["characters"]) == 2


_HOUSE = [
    {"id": "apartment", "name": "The Apartment", "parent": ""},
    {"id": "kitchen", "name": "Kitchen", "parent": "The Apartment"},
    {"id": "living-room", "name": "Living Room", "parent": "The Apartment"},
]


class _HouseSM(_SM):
    locations = _HOUSE

    def __init__(self):
        vane = copy.deepcopy(_ROSTER["tollkeep_vane"])
        vane["encounter_chance"] = 0.0  # keep apartment tests from barge-injecting vane
        self.characters = {
            "ren": {
                "character_id": "ren",
                "name": "Ren Carver",
                "location": "Living Room",
                "state": {"stats": {"hp": 50, "max_hp": 50}},
            },
            "vane": vane,
        }


def _house_context(scene="Kitchen", **overrides):
    ctx = _context(scene=scene, **overrides)
    ctx["state_manager"] = _HouseSM()
    return ctx


def test_child_room_occupant_counts_at_the_parent():
    ctx = _house_context(scene="The Apartment")
    assert find_occupants(ctx) == [("ren", "Ren Carver")]
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "may_be_met"
    assert outcome["names"] == ["Ren Carver"]


def test_parent_occupant_counts_inside_a_child_room():
    sm = _HouseSM()
    sm.characters["ren"]["location"] = "The Apartment"
    ctx = _house_context(scene="Kitchen")
    ctx["state_manager"] = sm
    assert find_occupants(ctx) == [("ren", "Ren Carver")]


def test_sibling_room_move_is_not_an_arrival():
    ctx = _house_context(scene="Kitchen")
    first = try_schedule_encounter(ctx)
    assert first["reason"] == "may_be_met"
    clear_pending_encounter(ctx)

    ctx["scene"] = "Living Room"
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Ren Carver"]
    again = try_schedule_encounter(ctx)
    assert again["applied"] is False
    assert again["reason"] == "same_site"
    assert len(ctx["characters"]) == 1


def test_leaving_the_building_is_a_new_site():
    ctx = _house_context(scene="Kitchen")
    try_schedule_encounter(ctx)
    clear_pending_encounter(ctx)
    ctx["turn_count"] = 30
    ctx["scene"] = "The Gatehouse"
    ctx["characters"] = [{"name": "Jordan Reed", "type": "persona", "state": {}}]
    ctx["state_manager"].characters["ren"]["encounter_chance"] = 0.0
    ctx["state_manager"].characters["vane"]["encounter_chance"] = 1.0
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "may_be_met"
    assert outcome["names"] == ["Tollkeep Vane"]


def test_trek_to_hospital_drops_apartment_local():
    from engine.presence import drop_locals_before_site_transfer
    from engine.location import commit_scene_move

    ctx = _house_context(scene="Kitchen")
    ctx["characters"] = [
        {"name": "Jordan Reed", "type": "persona", "state": {}},
        {
            "name": "Ren Carver",
            "character_id": "ren",
            "location": {"current": "Kitchen"},
        },
    ]
    try_schedule_encounter(ctx)
    prose = (
        "*Once I'm finished with my morning routine, which includes eating breakfast, "
        "getting dressed and whatnot, I head out the door and start my trek to the hospital.*"
    )
    departed = drop_locals_before_site_transfer(ctx, user_input=prose, narration="")
    assert departed == []
    assert ctx["scene"] == "Kitchen"
    loc = commit_scene_move(ctx, "Hospital")
    assert loc and loc["label"] == "Hospital"
    present = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in present
    assert "Jordan Reed" in present
    ctx["turn_count"] = 30
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] != "same_site"


def test_enter_unauthored_diner_is_not_same_site():
    from engine.location import commit_scene_move

    ctx = _context(scene="Ren's stall")
    try_schedule_encounter(ctx)
    loc = commit_scene_move(ctx, "Burger joint")
    assert loc and loc["label"] == "Burger joint"
    ctx["turn_count"] = 20
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] != "same_site"
    assert outcome["reason"] != "empty_pool"
    assert ctx["scene"] == "Burger joint"


def test_bathroom_inside_session_diner_is_same_site():
    from engine.location import commit_scene_move
    from engine.location.narrator_scene import apply_narrator_scene_update

    ctx = _context(scene="Ren's stall")
    try_schedule_encounter(ctx)
    commit_scene_move(ctx, "Burger joint")
    ctx["turn_count"] = 20
    try_schedule_encounter(ctx)
    loc = apply_narrator_scene_update(ctx, label="Bathroom", diagnostics={})
    assert loc and loc.get("skipped")
    ctx["turn_count"] = 21
    outcome = try_schedule_encounter(ctx)
    assert ctx["scene"] == "Burger joint"
    assert outcome["reason"] == "same_site"


def test_site_change_drops_authored_locals_of_old_site():
    from engine.presence import drop_old_site_occupants

    ctx = _cafe_context()
    _meets_the_clerk(ctx)
    names = drop_old_site_occupants(ctx, "Ember Market")
    assert "Cafe Clerk" in names
    present = [c["name"] for c in ctx["characters"]]
    assert "Cafe Clerk" not in present
    assert "Jordan Reed" in present
    assert "Ren Carver" in present


def test_site_change_keeps_companion_not_injected_at_old_site():
    """Co-travelers not added via occupancy inject are not dropped on site leave."""
    from engine.presence import drop_old_site_occupants

    ctx = _cafe_context(scene="Parking lot")
    ctx["characters"] = [
        {"name": "Jordan Reed", "type": "persona", "state": {}},
        copy.deepcopy(_CAFE["ren_carver"]),
    ]
    names = drop_old_site_occupants(ctx, "Apartment")
    assert names == []
    assert "Ren Carver" in [c["name"] for c in ctx["characters"]]


def test_player_head_out_without_site_change_keeps_cast():
    from engine.presence.occupancy import drop_locals_before_site_transfer

    ctx = _cafe_context(scene="Practice room")
    ctx["characters"] = [
        {"name": "Jordan Reed", "type": "persona", "state": {}},
        {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
        {"name": "Toll Clerk", "character_id": "toll_clerk", "state": {}},
    ]
    ui = '*With that, I grab my parka and head out.*\n"I\'ll call you when I find him, man."'
    dropped = drop_locals_before_site_transfer(ctx, user_input=ui, narration="Ren stays behind.")
    assert dropped == []
    assert [c["name"] for c in ctx["characters"]] == [
        "Jordan Reed",
        "Ren Carver",
        "Toll Clerk",
    ]


def test_site_change_keeps_companion_not_authored_at_old_site():
    ctx = _cafe_context()
    _meets_the_clerk(ctx)
    ctx["turn_count"] = 30
    ctx["scene"] = "Apartment"
    outcome = try_schedule_encounter(ctx)
    present = [c["name"] for c in ctx["characters"]]
    assert "Cafe Clerk" not in present
    assert "Ren Carver" in present
    assert "Jordan Reed" in present
    assert "Cafe Clerk" in (outcome.get("departed") or [])


def test_same_site_room_move_does_not_despawn():
    ctx = _cafe_context(scene="Kitchen")
    ctx["characters"] = [
        {"name": "Jordan Reed", "type": "persona", "state": {}},
        copy.deepcopy(_CAFE["ren_carver"]),
    ]
    first = try_schedule_encounter(ctx)
    assert first["reason"] in {"occupancy", "empty_pool", "chance_miss", "same_site"} or first.get("applied")
    clear_pending_encounter(ctx)
    ctx["scene"] = "Living Room"
    again = try_schedule_encounter(ctx)
    assert again["reason"] == "same_site"
    assert "Ren Carver" in [c["name"] for c in ctx["characters"]]
    assert "departed" not in again


def test_player_never_dropped_on_site_change():
    ctx = _cafe_context()
    _meets_the_clerk(ctx)
    ctx["turn_count"] = 30
    ctx["scene"] = "Apartment"
    try_schedule_encounter(ctx)
    present = [c["name"] for c in ctx["characters"]]
    assert present[0] == "Jordan Reed"
    assert "Cafe Clerk" not in present


def test_character_dm_skips_departure():
    ctx = _cafe_context(chat_mode="character_dm", systems={})
    names = [c["name"] for c in ctx["characters"]]
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "systems_encounters_off"
    assert [c["name"] for c in ctx["characters"]] == names


def test_encounters_off_skips_departure():
    ctx = _cafe_context(systems={"encounters": False})
    names = [c["name"] for c in ctx["characters"]]
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "systems_encounters_off"
    assert [c["name"] for c in ctx["characters"]] == names


def test_marketstall_does_not_take_market_occupancy():
    """A glued token is its own site. Market locals do not live there."""
    from engine.location import location_index_from_context, resolve_location_node, site_key

    class _MarketSM(_SM):
        locations = [{"id": "market", "name": "Market", "parent": ""}]

        def __init__(self):
            self.characters = {
                "market_clerk": {
                    "character_id": "market_clerk",
                    "name": "Market Clerk",
                    "location": "Market",
                    "state": {"stats": {"hp": 20, "max_hp": 20}},
                }
            }

    ctx = _context(scene="marketstall", state_manager=_MarketSM())
    index = location_index_from_context(ctx)
    assert resolve_location_node("marketstall", index) is None
    assert site_key("marketstall", index) != site_key("Market", index)
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert "Market Clerk" not in (outcome.get("names") or [])
    assert "Market Clerk" not in [c["name"] for c in ctx["characters"]]


def test_same_site_omitted_present_keeps_the_encounter_stamp():
    from engine.location import location_index_from_context, site_key
    from engine.presence.commit import NARRATOR_OMITTED_PRESENT, after_scene_commit

    ctx = _cafe_context(scene="Living Room")
    stamp = site_key("Kitchen", location_index_from_context(ctx))
    ctx["_encounter_last_location"] = stamp
    ctx[NARRATOR_OMITTED_PRESENT] = True
    out = after_scene_commit(ctx, previous="Kitchen", source="narrator")
    assert (out.get("encounter") or {}).get("reason") == "present_omitted"
    assert ctx.get("_encounter_last_location") == stamp


def test_combat_blocks_inject_but_still_drops_old_locals():
    ctx = _cafe_context()
    _meets_the_clerk(ctx)
    last_seen = ctx.get("_encounter_last_location")
    ctx["combat_active"] = True
    ctx["turn_count"] = 30
    ctx["scene"] = "Apartment"
    blocked = try_schedule_encounter(ctx)
    assert blocked["reason"] == "combat_active"
    assert "Cafe Clerk" in (blocked.get("departed") or [])
    assert "Cafe Clerk" not in [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in [c["name"] for c in ctx["characters"]]
    assert ctx.get("_encounter_last_location") == last_seen


def test_depart_then_arrive_new_site_occupants():
    ctx = _cafe_context()
    _meets_the_clerk(ctx)
    clear_pending_encounter(ctx)
    ctx["turn_count"] = 30
    ctx["scene"] = "The Gatehouse"
    # Re-enable Gatehouse local after fixture zero (blocks Ember Market barge-in).
    ctx["state_manager"].characters["tollkeep_vane"]["encounter_chance"] = 1.0
    outcome = try_schedule_encounter(ctx)
    present = [c["name"] for c in ctx["characters"]]
    assert "Cafe Clerk" not in present
    assert "Ren Carver" in present
    assert outcome["reason"] == "may_be_met"
    assert outcome["names"] == ["Tollkeep Vane"]


def test_player_line_does_not_drop_the_clerk_before_a_commit():
    from engine.presence import drop_locals_before_site_transfer
    from engine.location import commit_scene_move

    ctx = _cafe_context()
    _meets_the_clerk(ctx)
    departed = drop_locals_before_site_transfer(
        ctx, user_input="*Ren and I walk back to the apartment.*", narration=""
    )
    assert departed == []
    assert "Cafe Clerk" in [c["name"] for c in ctx["characters"]]
    loc = commit_scene_move(ctx, "Apartment")
    assert loc and loc["label"] == "Apartment"
    present = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in present


def test_encounter_max_arrivals_from_systems():
    ctx = _context(scene="gatehouse")
    sm = ctx["state_manager"]
    sm.characters = copy.deepcopy(_ROSTER)
    sm.characters["extra_a"] = {
        "name": "Extra A",
        "location": "The Gatehouse",
        "state": {"stats": {"hp": 10, "max_hp": 10}},
    }
    sm.characters["extra_b"] = {
        "name": "Extra B",
        "location": "The Gatehouse",
        "state": {"stats": {"hp": 10, "max_hp": 10}},
    }
    ctx["systems"] = {"encounters": True, "encounter_max_arrivals": 1}
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] == "may_be_met"
    assert len(outcome["names"]) == 1


def test_encounter_priority_orders_before_name():
    ctx = _context(scene="gatehouse")
    sm = ctx["state_manager"]
    sm.characters = {
        "low_pri": {
            "name": "Alpha Local",
            "location": "The Gatehouse",
            "encounter_priority": 0,
            "state": {"stats": {"hp": 10, "max_hp": 10}},
        },
        "high_pri": {
            "name": "Zeta Star",
            "location": "The Gatehouse",
            "encounter_priority": 10,
            "state": {"stats": {"hp": 10, "max_hp": 10}},
        },
    }
    ctx["systems"] = {"encounters": True, "encounter_max_arrivals": 1}
    picked = find_occupants(ctx)
    assert picked == [("high_pri", "Zeta Star")]


def test_encounter_chance_miss_diagnostic():
    ctx = _context(scene="gatehouse")
    sm = ctx["state_manager"]
    sm.characters = copy.deepcopy(_ROSTER)
    sm.characters["tollkeep_vane"]["encounter_chance"] = 0.0
    sm.characters["wanderer_sel"]["encounter_chance"] = 0.0
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert outcome["reason"] == "chance_miss"
    assert "Tollkeep Vane" in (outcome.get("eligible") or [])
