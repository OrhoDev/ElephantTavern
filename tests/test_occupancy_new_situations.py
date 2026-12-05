"""New occupancy situations: locals vs barge-in opt-in, per-draft rolls."""

from __future__ import annotations

import copy

from engine.presence import find_occupants_with_meta, try_schedule_encounter
from engine.presence.chance import encounter_roll_seed, roll_encounter


_ROSTER = {
    "cafe_clerk": {
        "character_id": "cafe_clerk",
        "name": "Cafe Clerk",
        "location": "Second Cup",
        "state": {"stats": {"hp": 20, "max_hp": 20}},
    },
    "mira": {
        "character_id": "mira",
        "name": "Mira Ashford",
        "location": "Ember Market",
        "work_location": "Ember Market",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
    "wallace": {
        "character_id": "wallace",
        "name": "Guild Officer Kesh",
        "location": "Kesh's Apartment",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
    "wanderer": {
        "character_id": "wanderer",
        "name": "Rim Wanderer",
        "location": "Ash Flats",
        "encounter_chance": 1.0,
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
}


class _SM:
    locations = [
        {"id": "second-cup", "name": "Second Cup", "parent": None},
        {"id": "ember-market", "name": "Ember Market", "parent": None},
        {"id": "crossing-gate", "name": "Crossing Gate", "parent": None},
        {"id": "ash-flats", "name": "Ash Flats", "parent": None},
        {"id": "wallace-apt", "name": "Kesh's Apartment", "parent": None},
    ]

    def __init__(self):
        self.characters = copy.deepcopy(_ROSTER)

    def get_character(self, ref):
        key = str(ref or "").strip().lower()
        for cid, data in self.characters.items():
            if key in (cid.lower(), str(data.get("name") or "").lower()):
                return data
        return None


def _ctx(scene: str, **overrides):
    ctx = {
        "characters": [{"name": "Jordan Reed", "type": "persona", "state": {}}],
        "user_character": "Jordan Reed",
        "scene": scene,
        "turn_count": 5,
        "memory_session_id": "occ-new-sit",
        "systems": {"encounters": True},
        "state_manager": _SM(),
    }
    ctx.update(overrides)
    return ctx


def test_authored_local_arrives_without_explicit_chance():
    """Mira at Ember Market: missing encounter_chance still means arrive on-site."""
    ctx = _ctx("Ember Market")
    out = try_schedule_encounter(ctx)
    assert out["applied"] is True
    assert "Mira Ashford" in (out.get("names") or [])
    assert "Guild Officer Kesh" not in (out.get("names") or [])
    assert "Cafe Clerk" not in (out.get("names") or [])


def test_unmarked_offsite_npc_does_not_barge_into_cafe():
    """Kesh is not a Second Cup local and has no encounter_chance → stays out."""
    ctx = _ctx("Second Cup")
    out = try_schedule_encounter(ctx)
    assert out["applied"] is True
    assert "Cafe Clerk" in (out.get("names") or [])
    assert "Guild Officer Kesh" not in (out.get("names") or [])
    assert "Mira Ashford" not in (out.get("names") or [])


def test_opt_in_wanderer_can_barge_without_location_ban_list():
    """Explicit encounter_chance mints a wanderer who may arrive off-home."""
    ctx = _ctx("Crossing Gate")
    # Gate has no authored local in this mini roster; wanderer is the only opt-in.
    meta = find_occupants_with_meta(ctx)
    assert "Rim Wanderer" in (meta.get("rolled_in") or [])
    assert "Cafe Clerk" in (meta.get("rolled_out") or [])
    out = try_schedule_encounter(ctx)
    assert out["applied"] is True
    assert "Rim Wanderer" in (out.get("names") or [])
    assert "Cafe Clerk" not in (out.get("names") or [])


def test_per_draft_nonce_changes_encounter_seed():
    ctx = _ctx("Ash Flats", turn_count=9)
    a = dict(ctx)
    a["_regen_nonce"] = "take-A"
    b = dict(ctx)
    b["_regen_nonce"] = "take-B"
    seed_a = encounter_roll_seed(a, site_key="ash-flats", entity_key="wanderer")
    seed_b = encounter_roll_seed(b, site_key="ash-flats", entity_key="wanderer")
    assert seed_a != seed_b
    # Mid probability: seeds differ so takes are independent (not turn-locked).
    ctx["state_manager"].characters["wanderer"]["encounter_chance"] = 0.37
    assert encounter_roll_seed(a, site_key="ash-flats", entity_key="wanderer") != (
        encounter_roll_seed(b, site_key="ash-flats", entity_key="wanderer")
    )


def test_draft_index_alone_also_splits_rolls_without_nonce():
    a = _ctx("Ash Flats", active_draft_index=0)
    b = _ctx("Ash Flats", active_draft_index=2)
    assert encounter_roll_seed(a, site_key="ash-flats", entity_key="wallace") != (
        encounter_roll_seed(b, site_key="ash-flats", entity_key="wallace")
    )


def test_zero_chance_blocks_even_authored_local():
    """Explicit 0.0 overrides the local default — Mira stays out even at home."""
    ctx = _ctx("Ember Market")
    # Drop the always-on wanderer so this case isolates Mira's zero gate.
    del ctx["state_manager"].characters["wanderer"]
    ctx["state_manager"].characters["mira"]["encounter_chance"] = 0.0
    meta = find_occupants_with_meta(ctx)
    assert "Mira Ashford" in (meta.get("eligible") or [])
    assert "Mira Ashford" in (meta.get("rolled_out") or [])
    assert "Mira Ashford" not in (meta.get("rolled_in") or [])
    out = try_schedule_encounter(ctx)
    assert out["applied"] is False
    assert out.get("reason") in {"chance_miss", "empty_pool"}
    assert "Mira Ashford" not in (out.get("names") or [])


def test_mid_chance_local_still_eligible_but_can_miss():
    """Partial chance keeps locals in the pool; roll outcome is seed-driven."""
    ctx = _ctx("Ember Market", turn_count=1)
    del ctx["state_manager"].characters["wanderer"]
    ctx["state_manager"].characters["mira"]["encounter_chance"] = 0.5
    meta = find_occupants_with_meta(ctx)
    assert "Mira Ashford" in (meta.get("eligible") or [])
    # Either rolled_in or rolled_out depending on seed; never silently dropped.
    assert ("Mira Ashford" in (meta.get("rolled_in") or [])) ^ (
        "Mira Ashford" in (meta.get("rolled_out") or [])
    )


def test_live_here_stamp_boosts_without_authored_home(monkeypatch):
    """Someone stamped live at scene counts as local even if card home differs."""
    ctx = _ctx("Crossing Gate")
    del ctx["state_manager"].characters["wanderer"]
    # Live stamp comes from memory attrs via roster map — stub that path.
    monkeypatch.setattr(
        "engine.location.build_roster_location_map",
        lambda _sm, _ctx=None: {
            "Guild Officer Kesh": "Crossing Gate",
            "guild officer kesh": "Crossing Gate",
        },
    )
    out = try_schedule_encounter(ctx)
    assert out["applied"] is True
    assert "Guild Officer Kesh" in (out.get("names") or [])
