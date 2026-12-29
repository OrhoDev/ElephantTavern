"""Technique mechanics — catalog energy cost / cooldown overrides ability_tiers."""

from __future__ import annotations

from engine.technique_mechanics import (
    calculate_technique_cost,
    commit_technique_use,
    cost_from_ability_tiers,
    lookup_technique_entry,
    mechanics_from_entry,
    normalize_mechanics,
    snapshot_technique_charge_state,
    technique_use_blocker,
    tick_cooldowns,
)

_CATALOG = {
    "ember-lance": {
        "id": "ember-lance",
        "name": "Ember Lance",
        "mechanics": {"energy_cost": 20, "cooldown": 2},
    },
    "gated-strike": {
        "id": "gated-strike",
        "name": "Gated Strike",
        "mechanics": {"energy_cost": 5, "requires_technique": "ember-lance"},
    },
}


def _actor(name="Rook", energy=50, techniques=("ember-lance",)):
    return {
        "name": name,
        "base_techniques": list(techniques),
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": energy, "max_energy": 50},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
        },
    }


def test_normalize_mechanics_safe_defaults():
    m = normalize_mechanics(None)
    assert m["energy_cost"] == 0
    assert m["cooldown"] == 0
    assert m["applies_status"] == ""


def test_normalize_mechanics_clamps_and_status():
    m = normalize_mechanics({
        "energy_cost": -5,
        "cooldown": 150,
        "applies_status": "  Bleeding  ",
        "requires_technique": " Ember Lance ",
    })
    assert m["energy_cost"] == 0
    assert m["cooldown"] == 99
    assert m["applies_status"] == "Bleeding"
    assert m["requires_technique"] == "Ember Lance"


def test_requirement_blocker():
    from engine.technique_mechanics import technique_requirement_blocker

    catalog = {
        "ember-lance": {
            "id": "ember-lance",
            "name": "Ember Lance",
            "mechanics": {
                "energy_cost": 10,
                "cooldown": 0,
                "requires_technique": "smoke-step",
            },
        },
        "smoke-step": {"id": "smoke-step", "name": "Smoke Step"},
    }
    locked = {"name": "Mira", "base_techniques": ["ember-lance"], "state": {}}
    assert technique_requirement_blocker("ember-lance", locked, catalog) == "Smoke Step"
    ready = {"name": "Mira", "base_techniques": ["ember-lance", "smoke-step"], "state": {}}
    assert technique_requirement_blocker("ember-lance", ready, catalog) is None



def test_mechanics_from_entry_requires_dict():
    assert mechanics_from_entry(None) is None
    assert mechanics_from_entry({"name": "X"}) is None
    assert mechanics_from_entry({"mechanics": {"energy_cost": 12}})["energy_cost"] == 12


def test_catalog_cost_beats_ability_tiers():
    catalog = {
        "ember-lance": {
            "id": "ember-lance",
            "name": "Ember Lance",
            "mechanics": {"energy_cost": 22, "cooldown": 3, "applies_status": ""},
        }
    }
    config = {
        "system_math": {
            "ability_tiers": [
                {"triggers": ["ember"], "cost": 5, "cooldown": 1},
            ]
        }
    }
    cost, cd = calculate_technique_cost("ember-lance", None, config, catalog=catalog)
    assert cost == 22
    assert cd == 3
    cost2, cd2 = calculate_technique_cost("Ember Lance", None, config, catalog=catalog)
    assert (cost2, cd2) == (22, 3)


def test_legacy_tiers_when_no_mechanics():
    catalog = {
        "smoke-step": {
            "id": "smoke-step",
            "name": "Smoke Step",
            "description": "Dash",
        }
    }
    config = {
        "system_math": {
            "ability_tiers": [
                {"triggers": ["smoke"], "cost": 8, "cooldown": 2},
            ]
        }
    }
    cost, cd = calculate_technique_cost("smoke-step", None, config, catalog=catalog)
    assert cost == 8
    assert cd == 2
    assert cost_from_ability_tiers("smoke dash", config) == (8, 2)


def test_trait_multiplier_still_applies():
    catalog = {
        "flare": {
            "id": "flare",
            "name": "Flare",
            "mechanics": {"energy_cost": 10, "cooldown": 0},
        }
    }
    config = {
        "system_math": {
            "trait_overrides": {
                "efficient-caster": {"energy_multiplier": 0.5},
            }
        }
    }
    char = {"base_techniques": ["flare", "efficient-caster"], "state": {}}
    cost, cd = calculate_technique_cost("flare", char, config, catalog=catalog)
    assert cost == 5
    assert cd == 0


def test_commit_charges_energy_and_cooldown():
    actor = _actor()
    ok, blocker = commit_technique_use(actor, "ember-lance", {}, catalog=_CATALOG)
    assert ok and blocker is None
    assert actor["state"]["stats"]["energy"] == 30
    assert actor["state"]["cooldowns"]["ember-lance"] == 2


def test_commit_refuses_on_cooldown_without_charging():
    actor = _actor()
    actor["state"]["cooldowns"]["ember-lance"] = 1
    ok, blocker = commit_technique_use(actor, "ember-lance", {}, catalog=_CATALOG)
    assert not ok
    assert "cooldown" in blocker
    assert actor["state"]["stats"]["energy"] == 50


def test_commit_refuses_when_status_blocks_action():
    actor = _actor()
    actor["state"]["status_effects"] = {"Stunned": 2}
    ok, blocker = commit_technique_use(actor, "ember-lance", {}, catalog=_CATALOG)
    assert not ok
    assert "cannot use techniques" in blocker
    assert actor["state"]["stats"]["energy"] == 50


def test_commit_refuses_without_energy():
    actor = _actor(energy=5)
    ok, blocker = commit_technique_use(actor, "ember-lance", {}, catalog=_CATALOG)
    assert not ok
    assert actor["state"]["stats"]["energy"] == 5


def test_commit_refuses_unknown_and_gated_techniques():
    stranger = _actor(techniques=())
    ok, blocker = commit_technique_use(stranger, "ember-lance", {}, catalog=_CATALOG)
    assert not ok
    assert "not unlocked" in blocker

    gated = _actor(techniques=("gated-strike",))
    assert technique_use_blocker(gated, "gated-strike", {}, catalog=_CATALOG) is not None
    ok, _ = commit_technique_use(gated, "gated-strike", {}, catalog=_CATALOG)
    assert not ok
    assert gated["state"]["stats"]["energy"] == 50


def test_missing_energy_blocks_positive_cost_without_inventing_a_pool():
    actor = _actor()
    actor["state"]["stats"] = {"hp": 100, "max_hp": 100}
    reason = technique_use_blocker(actor, "ember-lance", {}, catalog=_CATALOG)
    assert reason is not None
    assert "needs" in reason
    assert "0" in reason
    ok, blocker = commit_technique_use(actor, "ember-lance", {}, catalog=_CATALOG)
    assert not ok
    assert blocker
    assert "energy" not in actor["state"]["stats"]
    assert actor["state"]["cooldowns"] == {}


def test_free_technique_does_not_fabricate_an_energy_pool():
    catalog = {
        "tap": {
            "id": "tap",
            "name": "Tap",
            "mechanics": {"energy_cost": 0, "cooldown": 1},
        }
    }
    actor = _actor(techniques=("tap",))
    actor["state"]["stats"] = {"hp": 100}
    ok, blocker = commit_technique_use(actor, "tap", {}, catalog=catalog)
    assert ok and blocker is None
    assert "energy" not in actor["state"]["stats"]
    assert actor["state"]["cooldowns"]["tap"] == 1


def test_technique_charge_rolls_back_on_hard_rule_block():
    from engine.pipeline import TurnContextState, TurnPipeline

    actor = _actor()
    snap = snapshot_technique_charge_state(actor)
    ok, _ = commit_technique_use(actor, "ember-lance", {}, catalog=_CATALOG)
    assert ok
    assert actor["state"]["stats"]["energy"] == 30
    assert actor["state"]["cooldowns"]["ember-lance"] == 2

    pipeline = TurnPipeline.__new__(TurnPipeline)
    pipeline.tc = TurnContextState(
        user_input="I use Ember Lance",
        context={"scene": "a room", "characters": [actor], "turn_count": 3},
    )
    pipeline.tc.technique_charge_snapshots = [(actor, snap)]
    pipeline.tc.rule_violation = {
        "blocked": True,
        "reason": "rule_violation",
        "message": "Hard rule forbids this.",
    }
    result = pipeline._build_rule_blocked_turn()
    assert result["blocked"] is True
    assert actor["state"]["stats"]["energy"] == 50
    assert actor["state"]["cooldowns"] == {}


def test_refused_npc_technique_clears_beat():
    from types import SimpleNamespace

    from engine.pipeline import TurnContextState, TurnPipeline

    actor = _actor(energy=0)
    sm = SimpleNamespace(
        techniques={"ember-lance": {}},
        techniques_catalog=_CATALOG,
        config={},
    )
    pipeline = TurnPipeline.__new__(TurnPipeline)
    pipeline.tc = TurnContextState(
        user_input="wait",
        context={
            "scene": "a room",
            "characters": [actor],
            "user_character": "Rook",
            "state_manager": sm,
            "turn_count": 3,
        },
    )
    pipeline.tc.state = sm
    parsed = {
        "Rook": {
            "action": "fires Ember Lance at the gate",
            "beat": "a column of fire",
        }
    }
    pipeline._apply_npc_technique_rules(parsed)
    assert parsed["Rook"]["action"] == "aborts the attack mid-motion and resets stance"
    assert "beat" not in parsed["Rook"]
    assert actor["state"]["stats"]["energy"] == 0


def test_lookup_by_name(tmp_path, monkeypatch):
    import engine.library_io as lib_io
    import engine.library_ops as ops

    tech_file = tmp_path / "techniques.json"
    tech_dir = tmp_path / "techniques"
    monkeypatch.setattr(ops, "TECHNIQUES_FILE", tech_file)
    monkeypatch.setattr(ops, "TECHNIQUES_MEDIA_DIR", tech_dir)
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", tech_file)
    monkeypatch.setattr(lib_io, "TECHNIQUES_MEDIA_DIR", tech_dir)
    tech_file.write_text("{}", encoding="utf-8")
    tech_dir.mkdir(parents=True, exist_ok=True)

    created = ops.create_technique({
        "name": "Ash Veil",
        "description": "Smoke screen",
        "mechanics": {"energy_cost": 15, "cooldown": 1, "applies_status": "Blinded"},
    })
    assert created["mechanics"]["energy_cost"] == 15
    assert created["mechanics"]["applies_status"] == "Blinded"

    found = lookup_technique_entry("Ash Veil")
    assert found and found["id"] == created["id"]

    ops.update_technique(created["id"], {"mechanics": None})
    cleared = ops.get_technique(created["id"])
    assert "mechanics" not in cleared


def test_tick_cooldowns_skips_a_bad_row_and_counts_the_rest():
    ready = _actor("Ready")
    ready["state"]["cooldowns"] = {"ember-lance": 1}
    broken = {"name": "Broken", "state": {"cooldowns": {"ember-lance": "soon", "guard": "2"}}}
    later = _actor("Later")
    later["state"]["cooldowns"] = {"ember-lance": 2}
    bare = {"name": "Bare"}

    for person in (ready, broken, later, bare, "not-a-character"):
        tick_cooldowns(person)

    assert "ember-lance" not in ready["state"]["cooldowns"]
    assert broken["state"]["cooldowns"]["ember-lance"] == "soon"
    assert broken["state"]["cooldowns"]["guard"] == 1
    assert later["state"]["cooldowns"]["ember-lance"] == 1
    assert "state" not in bare


def test_cooldown_counts_the_turns_after_the_use():
    for turns in (1, 2):
        catalog = {"dash": {"id": "dash", "name": "Dash", "mechanics": {"cooldown": turns}}}
        actor = _actor(techniques=("dash",))
        blocked = 0
        before = snapshot_technique_charge_state(actor)
        assert commit_technique_use(actor, "dash", {}, catalog=catalog)[0]
        tick_cooldowns(actor, [(actor, before)])
        while technique_use_blocker(actor, "dash", {}, catalog=catalog):
            blocked += 1
            tick_cooldowns(actor)
        assert blocked == turns
