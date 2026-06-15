"""Unit tests for analyst vitals_delta application."""

from engine.vitals_apply import (
    apply_vitals_delta,
    damage_tiers_from_context,
    ghost_command_kind,
    ghost_command_target,
    severity_to_hp_delta,
    should_skip_ghost_command,
)


def _char(hp=100, max_hp=100, ce=50):
    return {
        "name": "Maki Zenin",
        "state": {
            "stats": {"hp": hp, "max_hp": max_hp, "ce": ce, "max_energy": 100},
            "conditions": [],
        },
    }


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
            "entity": "Maki Zenin",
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
    assert ch["state"]["stats"]["hp"] == 5
    assert any(e.get("type") == "impact" for e in events)


def test_apply_vitals_delta_fatal_defeated():
    ch = _char(hp=10)
    apply_vitals_delta(
        ch,
        {"entity": "Maki", "impact_severity": "fatal", "ce_delta": 0},
        {},
    )
    assert ch["state"]["stats"]["hp"] == 0
    assert "Incapacitated" in ch["state"]["conditions"]


def test_apply_vitals_delta_condition_add_remove():
    ch = _char()
    ch["state"]["conditions"] = ["Stunned"]
    apply_vitals_delta(
        ch,
        {
            "entity": "Maki",
            "impact_severity": "none",
            "ce_delta": 0,
            "condition_applied": "bleeding",
            "condition_removed": "Stunned",
        },
        {},
    )
    assert "bleeding" in ch["state"]["conditions"]
    assert "Stunned" not in ch["state"]["conditions"]


def test_ghost_dedup_when_analyst_applied_hp():
    applied = {"maki zenin": {"hp"}}
    assert should_skip_ghost_command("/damage 20 maki", applied) is True
    assert ghost_command_target("/damage 20 maki") == "maki"
    assert ghost_command_kind("/damage 20 maki") == "hp"


def test_ghost_not_skipped_when_different_kind():
    applied = {"maki zenin": {"hp"}}
    assert should_skip_ghost_command("/stat ce -10 maki", applied) is False


def test_default_damage_tiers():
    tiers = damage_tiers_from_context({})
    assert tiers["minor"] == 5
    assert tiers["major"] == 30
