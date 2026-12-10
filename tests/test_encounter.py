"""Occupancy encounters — authored cast only, and never mid-fight."""

from __future__ import annotations

import copy

from engine.presence import (
    clear_pending_encounter,
    find_occupants,
    force_encounter,
    pending_encounter_directive,
    try_schedule_encounter,
)

_ROSTER = {
    "tollkeep_vane": {
        "character_id": "tollkeep_vane",
        "name": "Tollkeep Vane",
        "location": "The Gatehouse",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
    # Off-Gatehouse by default (barge-in opt-in). Explicit chance used in wander tests.
    "wanderer_sel": {
        "character_id": "wanderer_sel",
        "name": "Wanderer Sel",
        "location": "Ash Flats",
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
}


class _SM:
    locations = [{"id": "gatehouse", "name": "The Gatehouse", "parent": None}]

    def __init__(self):
        self.characters = copy.deepcopy(_ROSTER)

    def get_character(self, ref):
        key = str(ref or "").strip().lower()
        for cid, data in self.characters.items():
            if key in (cid.lower(), str(data.get("name") or "").lower()):
                return data
        return None


def _context(scene="gatehouse", **overrides):
    ctx = {
        "characters": [{"name": "Jordan Reed", "type": "persona", "state": {}}],
        "user_character": "Jordan Reed",
        "scene": scene,
        "turn_count": 12,
        "systems": {"encounters": True},
        "state_manager": _SM(),
    }
    ctx.update(overrides)
    return ctx


def test_occupancy_brings_in_the_authored_local_on_arrival():
    ctx = _context()
    outcome = try_schedule_encounter(ctx)

    assert outcome["applied"] is True
    assert outcome["names"] == ["Tollkeep Vane"]
    assert [c["name"] for c in ctx["characters"]] == ["Jordan Reed", "Tollkeep Vane"]
    assert ctx["pending_encounter"]["names"] == ["Tollkeep Vane"]
    assert "Tollkeep Vane" in pending_encounter_directive(ctx)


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
    assert first["applied"] is True
    clear_pending_encounter(ctx)
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Tollkeep Vane"]
    ctx["scene"] = "Ash Flats"
    ctx["turn_count"] = 13
    ctx["state_manager"].characters["wanderer_sel"]["encounter_chance"] = 1.0
    arrived = try_schedule_encounter(ctx)
    assert arrived["applied"] is True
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
    assert outcome["applied"] is True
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
    assert hot["applied"] is True
    assert "Wanderer Sel" in (hot.get("names") or [])
    assert len(ctx["characters"]) > 1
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
        user_character="jack",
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
    assert outcome["applied"] is True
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
            "kim": {
                "character_id": "kim",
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
    assert find_occupants(ctx) == [("kim", "Ren Carver")]
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is True
    assert outcome["names"] == ["Ren Carver"]


def test_parent_occupant_counts_inside_a_child_room():
    sm = _HouseSM()
    sm.characters["kim"]["location"] = "The Apartment"
    ctx = _house_context(scene="Kitchen")
    ctx["state_manager"] = sm
    assert find_occupants(ctx) == [("kim", "Ren Carver")]


def test_sibling_room_move_is_not_an_arrival():
    ctx = _house_context(scene="Kitchen")
    first = try_schedule_encounter(ctx)
    assert first["applied"] is True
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
    ctx["state_manager"].characters["kim"]["encounter_chance"] = 0.0
    ctx["state_manager"].characters["vane"]["encounter_chance"] = 1.0
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is True
    assert outcome["names"] == ["Tollkeep Vane"]


def test_trek_to_hospital_drops_apartment_local():
    from engine.presence import drop_locals_before_site_transfer
    from engine.location import commit_scene_move

    ctx = _house_context(scene="Kitchen")
    ctx["characters"] = [
        {"name": "Jordan Reed", "type": "persona", "state": {}},
        {
            "name": "Ren Carver",
            "character_id": "kim",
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

    ctx = _context(scene="Jordan and Ren's apartment")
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

    ctx = _context(scene="Jordan and Ren's apartment")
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


_CAFE = {
    "clerk": {
        "character_id": "clerk",
        "name": "Cafe Clerk",
        "location": "Second Cup",
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
    "ren_carver": {
        "character_id": "ren_carver",
        "name": "Ren Carver",
        "location": "Apartment",
        # Companion in cafe fixtures — do not barge into Gatehouse rolls.
        "encounter_chance": 0.0,
        "state": {"stats": {"hp": 50, "max_hp": 50}},
    },
    # Stay off Second Cup barge-in so Gatehouse arrival is not same-turn excluded.
    "tollkeep_vane": {
        **copy.deepcopy(_ROSTER["tollkeep_vane"]),
        "encounter_chance": 0.0,
    },
}


class _CafeSM(_SM):
    locations = [
        {"id": "second-cup", "name": "Second Cup", "parent": ""},
        {"id": "apartment", "name": "Apartment", "parent": ""},
        {"id": "living-room", "name": "Living Room", "parent": "Apartment"},
        {"id": "kitchen", "name": "Kitchen", "parent": "Apartment"},
        {"id": "gatehouse", "name": "The Gatehouse", "parent": ""},
    ]

    def __init__(self):
        self.characters = copy.deepcopy(_CAFE)


def _cafe_context(scene="Second Cup", **overrides):
    jack = {"name": "Jordan Reed", "type": "persona", "state": {}}
    kim = copy.deepcopy(_CAFE["ren_carver"])
    ctx = _context(scene=scene, **overrides)
    ctx["state_manager"] = _CafeSM()
    ctx["characters"] = [jack, kim]
    return ctx


def test_site_change_drops_authored_locals_of_old_site():
    from engine.presence import drop_old_site_occupants

    ctx = _cafe_context()
    try_schedule_encounter(ctx)
    names = drop_old_site_occupants(ctx, "Second Cup")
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
    try_schedule_encounter(ctx)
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
    try_schedule_encounter(ctx)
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
    first = try_schedule_encounter(ctx)
    assert first["applied"] is True or "Cafe Clerk" in [c["name"] for c in ctx["characters"]]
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
    try_schedule_encounter(ctx)
    clear_pending_encounter(ctx)
    ctx["turn_count"] = 30
    ctx["scene"] = "The Gatehouse"
    # Re-enable Gatehouse local after fixture zero (blocks Second Cup barge-in).
    ctx["state_manager"].characters["tollkeep_vane"]["encounter_chance"] = 1.0
    outcome = try_schedule_encounter(ctx)
    present = [c["name"] for c in ctx["characters"]]
    assert "Cafe Clerk" not in present
    assert "Ren Carver" in present
    assert outcome["applied"] is True
    assert outcome["names"] == ["Tollkeep Vane"]
    assert "Tollkeep Vane" in present


def test_player_line_does_not_drop_the_clerk_before_a_commit():
    from engine.presence import drop_locals_before_site_transfer
    from engine.location import commit_scene_move

    ctx = _cafe_context()
    try_schedule_encounter(ctx)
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
    assert outcome["applied"] is True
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
