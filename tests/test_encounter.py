"""Occupancy encounters — authored cast only, and never mid-fight."""

from __future__ import annotations

import copy

from engine.encounter import (
    ENCOUNTER_COOLDOWN_TURNS,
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
        "characters": [{"name": "Jack Doyle", "type": "persona", "state": {}}],
        "user_character": "Jack Doyle",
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
    assert [c["name"] for c in ctx["characters"]] == ["Jack Doyle", "Tollkeep Vane"]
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


def test_returning_within_the_cooldown_is_skipped():
    ctx = _context()
    first = try_schedule_encounter(ctx)
    assert first["applied"] is True
    clear_pending_encounter(ctx)
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Tollkeep Vane"]

    ctx["scene"] = "Ash Flats"
    ctx["turn_count"] = 12 + ENCOUNTER_COOLDOWN_TURNS
    arrived = try_schedule_encounter(ctx)
    assert arrived["applied"] is True
    assert "Wanderer Sel" in (arrived.get("names") or [])
    clear_pending_encounter(ctx)

    ctx["scene"] = "gatehouse"
    ctx["turn_count"] = 12 + ENCOUNTER_COOLDOWN_TURNS + 1
    blocked = try_schedule_encounter(ctx)
    assert blocked["applied"] is False
    assert blocked["reason"] == "cooldown"


def test_cooldown_blocked_site_is_not_marked_seen():
    ctx = _context()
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


def test_nobody_is_invented_for_an_empty_place():
    ctx = _context(scene="Salt Pier")
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is False
    assert outcome["reason"] == "no_authored_occupants"
    assert len(ctx["characters"]) == 1


def test_force_encounter_ignores_cooldown_but_not_authorship():
    ctx = _context()
    try_schedule_encounter(ctx)
    clear_pending_encounter(ctx)
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Tollkeep Vane"]

    forced = force_encounter(ctx)
    assert forced["applied"] is True
    assert forced["reason"] == "forced"

    ctx["scene"] = "Salt Pier"
    assert force_encounter(ctx)["applied"] is False


def test_arrival_reaches_the_narrator_prompt():
    from engine.context.runtime import build_prompt, create_context
    from engine.state_manager import StateManager

    ctx = create_context(
        state_manager=StateManager(world_name="standalone"),
        characters=[{"name": "Kim", "state": {"stats": {"hp": 50, "max_hp": 50}}}],
        user_character="jack",
        scene="Apartment",
        mode="api",
    )
    ctx["pending_encounter"] = {"location": "Apartment", "names": ["Tollkeep Vane"]}

    prompt = build_prompt(ctx, "I look around.")
    assert "<encounter>" in prompt
    assert "Tollkeep Vane is now present at Apartment" in prompt
    assert "0b. ENCOUNTER" in prompt

    clear_pending_encounter(ctx)
    assert "<encounter>" not in build_prompt(ctx, "I look around.")


def test_hint_filters_candidates_by_name():
    ctx = _context()
    assert find_occupants(ctx, hint="vane") == [("tollkeep_vane", "Tollkeep Vane")]
    assert find_occupants(ctx, hint="smuggler") == []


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
        self.characters = {
            "kim": {
                "character_id": "kim",
                "name": "Kim Pine",
                "location": "Living Room",
                "state": {"stats": {"hp": 50, "max_hp": 50}},
            },
            "vane": copy.deepcopy(_ROSTER["tollkeep_vane"]),
        }


def _house_context(scene="Kitchen", **overrides):
    ctx = _context(scene=scene, **overrides)
    ctx["state_manager"] = _HouseSM()
    return ctx


def test_child_room_occupant_counts_at_the_parent():
    ctx = _house_context(scene="The Apartment")
    assert find_occupants(ctx) == [("kim", "Kim Pine")]
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is True
    assert outcome["names"] == ["Kim Pine"]


def test_parent_occupant_counts_inside_a_child_room():
    sm = _HouseSM()
    sm.characters["kim"]["location"] = "The Apartment"
    ctx = _house_context(scene="Kitchen")
    ctx["state_manager"] = sm
    assert find_occupants(ctx) == [("kim", "Kim Pine")]


def test_sibling_room_move_is_not_an_arrival():
    ctx = _house_context(scene="Kitchen")
    first = try_schedule_encounter(ctx)
    assert first["applied"] is True
    clear_pending_encounter(ctx)

    ctx["scene"] = "Living Room"
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Kim Pine"]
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
    ctx["characters"] = [{"name": "Jack Doyle", "type": "persona", "state": {}}]
    outcome = try_schedule_encounter(ctx)
    assert outcome["applied"] is True
    assert outcome["names"] == ["Tollkeep Vane"]


def test_enter_unauthored_diner_is_not_same_site():
    from engine.location_context import apply_explicit_location_move

    ctx = _context(scene="Jack and Kim's apartment")
    try_schedule_encounter(ctx)
    loc = apply_explicit_location_move(
        ctx,
        user_input="*Kim and I enter the burger joint.*",
        narration="",
    )
    assert loc and loc["label"] == "Burger joint"
    ctx["turn_count"] = 20
    outcome = try_schedule_encounter(ctx)
    assert outcome["reason"] != "same_site"
    assert outcome["reason"] == "no_authored_occupants"
    assert ctx["scene"] == "Burger joint"


def test_bathroom_inside_session_diner_is_same_site():
    from engine.location_context import apply_explicit_location_move

    ctx = _context(scene="Jack and Kim's apartment")
    try_schedule_encounter(ctx)
    apply_explicit_location_move(ctx, user_input="*We enter the burger joint.*", narration="")
    ctx["turn_count"] = 20
    try_schedule_encounter(ctx)
    loc = apply_explicit_location_move(ctx, user_input="*I go to the bathroom.*", narration="")
    assert loc and loc["label"] == "Bathroom"
    ctx["turn_count"] = 21
    outcome = try_schedule_encounter(ctx)
    assert ctx["scene"] == "Bathroom"
    assert outcome["reason"] == "same_site"
