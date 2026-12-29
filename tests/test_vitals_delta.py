"""Unit tests for analyst vitals_delta application."""

from engine.vitals_apply import (
    apply_vitals_delta,
    damage_tiers_from_context,
    ghost_command_kind,
    ghost_command_target,
    is_allowed_narrator_ghost,
    severity_to_hp_delta,
    should_skip_ghost_command,
)


def _char(hp=100, max_hp=100, ce=50):
    return {
        "name": "Guild Officer Kesh",
        "state": {
            "stats": {"hp": hp, "max_hp": max_hp, "ce": ce, "max_energy": 100},
            "conditions": [],
        },
    }


def test_stated_damage_does_not_land_on_someone_else():
    """A number stated for one person must not replace severity on another."""
    kesh = _char(hp=100)
    kaelen = {
        "name": "Kaelen",
        "state": {"stats": {"hp": 100, "max_hp": 100}, "conditions": []},
    }
    ctx = {
        "characters": [kaelen, kesh],
        "_analyst_message": (
            "Kaelen takes 25 damage. Guild Officer Kesh takes 5 damage."
        ),
    }
    apply_vitals_delta(
        kesh,
        {"entity": "Guild Officer Kesh", "impact_severity": "major", "ce_delta": 0},
        ctx,
    )
    apply_vitals_delta(
        kaelen,
        {"entity": "Kaelen", "impact_severity": "minor", "ce_delta": 0},
        ctx,
    )
    assert kesh["state"]["stats"]["hp"] == 95
    assert kaelen["state"]["stats"]["hp"] == 75


def test_stated_damage_seeds_hp_from_the_attribute(fresh_db):
    from engine.memory.attributes import set_attribute
    from engine.memory.identity import create_entity

    create_entity("Kaelen", "character", world_id="vital-world")
    from engine.memory.identity import get_entity_id_by_name

    eid = get_entity_id_by_name("Kaelen", world_id="vital-world")
    set_attribute(eid, "vitals.hp", 100, "int", source="architect")
    char = {"name": "Kaelen"}
    ctx = {
        "world": "vital-world",
        "characters": [char],
        "_analyst_message": "The blade catches Kaelen across the ribs. He takes 25 damage.",
    }
    changed, kinds = apply_vitals_delta(
        char,
        {"entity": "Kaelen", "impact_severity": "moderate", "ce_delta": -25},
        ctx,
    )
    assert changed is True
    assert "hp" in kinds
    assert "ce" not in kinds
    assert char["state"]["stats"]["hp"] == 75


def test_severity_to_hp_delta_medium():
    ch = _char()
    ctx = {"state_manager": type("SM", (), {"config": {"system_math": {"damage_tiers": {"medium": 15}}}})()}
    assert severity_to_hp_delta("medium", ch, ctx) == -15


def test_severity_fatal_zeros_hp():
    ch = _char(hp=42)
    assert severity_to_hp_delta("fatal", ch, {}) == -42


def test_apply_vitals_delta_damage_and_incapacitation():
    ch = _char(hp=20)
    events = []
    changed, kinds = apply_vitals_delta(
        ch,
        {
            "entity": "Guild Officer Kesh",
            "impact_severity": "medium",
            "ce_delta": 0,
            "condition_applied": "none",
            "condition_removed": "none",
        },
        {},
        turn_events=events,
    )
    assert changed
    assert "hp" in kinds
    assert 0 <= ch["state"]["stats"]["hp"] <= 8
    assert any(e.get("type") == "impact" for e in events)


def test_apply_vitals_delta_fatal_defeated():
    ch = _char(hp=10)
    apply_vitals_delta(
        ch,
        {"entity": "Kesh", "impact_severity": "fatal", "ce_delta": 0},
        {},
    )
    assert ch["state"]["stats"]["hp"] == 0
    assert "Incapacitated" in ch["state"]["conditions"]


def test_apply_vitals_delta_condition_add_remove():
    """A catalog status lands as a real effect, not just a condition label."""
    ch = _char()
    ch["state"]["conditions"] = ["Stunned"]
    ch["state"]["status_effects"] = {"Stunned": 1}
    changed, kinds = apply_vitals_delta(
        ch,
        {
            "entity": "Kesh",
            "impact_severity": "none",
            "ce_delta": 0,
            "condition_applied": "bleeding",
            "condition_removed": "Stunned",
        },
        {},
    )
    conditions = [str(c).lower() for c in ch["state"]["conditions"]]
    statuses = {str(k).lower() for k in ch["state"]["status_effects"]}
    assert changed and "condition" in kinds
    assert "bleeding" in conditions
    assert "bleeding" in statuses
    assert "stunned" not in conditions
    assert "stunned" not in statuses


def test_unauthored_condition_is_dropped():
    """An invented affliction must not become a label with no mechanics."""
    ch = _char()
    delta = {
        "entity": "Kesh",
        "impact_severity": "none",
        "ce_delta": 0,
        "condition_applied": "hexed by the moon",
    }
    changed, kinds = apply_vitals_delta(ch, delta, {})

    assert not changed
    assert "condition" not in kinds
    assert ch["state"]["conditions"] == []
    assert delta["unapplied_kinds"] == ["condition"]


def test_ghost_dedup_when_analyst_applied_hp():
    applied = {"kesh": {"hp"}}
    assert should_skip_ghost_command("/damage 20 guild_officer_kesh", applied) is True
    assert ghost_command_target("/damage 20 guild_officer_kesh") == "guild_officer_kesh"
    assert ghost_command_kind("/damage 20 guild_officer_kesh") == "hp"


def test_non_hp_ghost_commands_are_dropped():
    applied = {"kesh": {"hp"}}
    assert should_skip_ghost_command("/stat ce -10 guild_officer_kesh", applied) is True
    assert should_skip_ghost_command("/stat energy -10 guild_officer_kesh", applied) is True
    assert should_skip_ghost_command("/spawn ghost", applied) is True
    assert is_allowed_narrator_ghost("/damage 20 guild_officer_kesh") is True
    assert is_allowed_narrator_ghost("/heal 5 guild_officer_kesh") is True


def test_untracked_hp_is_reported_not_silently_dropped():
    """Damage against a character with no hp stat must not vanish unnoticed."""
    ch = {"name": "Kaelen", "state": {"stats": {"ce": 30}, "conditions": []}}
    delta = {"entity": "Kaelen", "impact_severity": "medium", "ce_delta": -10}

    changed, kinds = apply_vitals_delta(ch, delta, {})

    assert changed
    assert kinds == {"ce"}
    assert delta["unapplied_kinds"] == ["hp"]


def test_ce_delta_stops_at_the_authored_ceiling():
    ch = {"name": "Kaelen", "state": {"stats": {"ce": 90, "max_energy": 100}, "conditions": []}}
    changed, kinds = apply_vitals_delta(
        ch, {"entity": "Kaelen", "impact_severity": "none", "ce_delta": 40}, {},
    )
    assert changed
    assert kinds == {"ce"}
    assert ch["state"]["stats"]["ce"] == 100


def test_ce_delta_does_not_fabricate_an_energy_pool():
    """A character with no energy stat should not gain one from a ce_delta."""
    ch = {"name": "Kaelen", "state": {"stats": {"hp": 100}, "conditions": []}}
    delta = {"entity": "Kaelen", "impact_severity": "none", "ce_delta": -10}

    changed, kinds = apply_vitals_delta(ch, delta, {})

    assert changed is False
    assert kinds == set()
    assert "energy" not in ch["state"]["stats"]
    assert "ce" not in ch["state"]["stats"]
    assert delta["unapplied_kinds"] == ["ce"]


def test_default_damage_tiers():
    tiers = damage_tiers_from_context({})
    assert tiers["minor"] == (3, 8)
    assert tiers["major"] == (25, 40)


def _world(**tiers):
    return {"state_manager": type("SM", (), {"config": {"system_math": {"damage_tiers": tiers}}})()}


def test_every_hit_rolls_inside_the_range_of_its_level():
    rolls = {-severity_to_hp_delta("medium", _char(), _world(medium=[12, 20])) for _ in range(600)}
    assert rolls == set(range(12, 21))
    assert {-severity_to_hp_delta("major", _char(), {}) for _ in range(300)} <= set(range(25, 41))


def test_ranges_survive_odd_input():
    tiers = damage_tiers_from_context(_world(minor=[9, 4], medium=15, major=["x", 3]))
    assert tiers["minor"] == (4, 9)
    assert tiers["medium"] == (15, 15), "a 0.9 world with one number keeps it"
    assert tiers["major"] == (25, 40), "nonsense falls back to the default"


def test_unconscious_action_and_overspend_are_contradictions():
    from engine.analyst.validate_ops import sheet_contradiction_notes

    unconscious = sheet_contradiction_notes(
        "Kaelen leaps to his feet and sprints across the room, landing a flying kick.",
        {"Kaelen": {"vitals.hp": 0, "status.condition": "unconscious"}},
    )
    assert any(row.get("flag") == "contradiction" for row in unconscious)
    assert all(row.get("committed") is False for row in unconscious)

    gold = sheet_contradiction_notes(
        "Kaelen reaches into his pouch and counts out 1000 gold coins for the merchant.",
        {"Kaelen": {"inventory.gold": 15}},
    )
    assert gold[0]["flag"] == "contradiction"
    assert gold[0]["attribute"] == "inventory.gold"
    assert gold[0]["committed"] is False

    quiet = sheet_contradiction_notes(
        "Kaelen counts out 10 gold coins.",
        {"Kaelen": {"inventory.gold": 15}},
    )
    assert quiet == []


def test_stated_damage_survives_alias_vitals_delta(fresh_db):
    from engine.analyst import execute_analyst_pipeline
    from engine.memory_store import (
        create_entity,
        get_active_attributes,
        get_entity_id_by_name,
        set_attribute,
    )

    create_entity("Kaelen", "character", world_id="vital-world")
    eid = get_entity_id_by_name("Kaelen", world_id="vital-world")
    set_attribute(eid, "vitals.hp", 100, "int", source="architect")
    ctx = {
        "memory_session_id": "vital-alias",
        "characters": [{"name": "Kaelen"}],
        "scene": "A dark stone chamber.",
        "world": "vital-world",
    }

    def _ask(prompt, system, temperature=0.2, max_tokens=512, **kw):
        return (
            '{"changes":[{"type":"vitals_delta","target":"Kaelen","vitals":{"hp":-25}}]}',
            0,
            0,
            None,
        )

    res = execute_analyst_pipeline(
        "The blade catches Kaelen across the ribs. He takes 25 damage.",
        ctx,
        _ask,
    )
    assert res["status"] == "success"
    attrs = get_active_attributes(eid)
    assert int(float(attrs.get("vitals.hp"))) == 75
