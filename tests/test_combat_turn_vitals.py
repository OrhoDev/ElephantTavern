"""Unit tests for Python combat vitals before analyst."""

from types import SimpleNamespace

from engine.combat.turn_vitals import resolve_and_apply_combat_vitals
from engine.context import create_context
from engine.state_manager import StateManager


def _tc(user_input, characters, *, is_combat=False, tech_name="", dpr_mode="combat"):
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=characters,
        user_character="jordan",
        scene="Arena",
        mode="api",
    )
    ctx["systems"] = {"techniques": True, "analyst": False}
    ctx["combat_active"] = dpr_mode == "combat"
    diag = {"dpr": {"mode": dpr_mode}}
    return SimpleNamespace(
        context=ctx,
        state=sm,
        user_input=user_input,
        is_combat=is_combat,
        tech_name=tech_name,
        diagnostics=diag,
        turn_events=[],
        parsed_decisions={},
        npc_decisions="",
    )


def test_named_technique_applies_damage_to_named_npc():
    player = {
        "name": "Jordan",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50}},
    }
    npc = {
        "name": "Rook",
        "character_id": "rook",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    tc = _tc("I use Ember Lance on Rook.", [player, npc], is_combat=True, tech_name="ember-lance")
    start = npc["state"]["stats"]["hp"]
    out = resolve_and_apply_combat_vitals(tc)
    assert out.get("applied")
    assert npc["state"]["stats"]["hp"] < start
    assert tc.context.get("_turn_vitals_committed")


def test_sys_command_not_used_narrator_path_unchanged_hp_without_combat_signal():
    npc = {
        "name": "Rook",
        "character_id": "rook",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    player = {
        "name": "Jordan",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    tc = _tc("look around", [player, npc], dpr_mode="social")
    start = npc["state"]["stats"]["hp"]
    out = resolve_and_apply_combat_vitals(tc)
    assert out.get("skipped") == "not_combat"
    assert npc["state"]["stats"]["hp"] == start


def test_extractor_hint_includes_committed_vitals():
    from engine.analyst.extract import build_extractor_prompt

    ctx = {"_turn_vitals_committed": {"rook": ["hp"]}}
    _sys, prompt, _fit = build_extractor_prompt(
        "msg",
        "{}",
        extract_context=ctx,
        extraction_mode="combat",
    )
    assert "PYTHON VITALS" in prompt
    assert "rook" in prompt


def _living(name, cid, hp=40):
    return {
        "name": name,
        "character_id": cid,
        "state": {"stats": {"hp": hp, "max_hp": hp}},
    }


def _player():
    return {
        "name": "Jordan",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50}},
    }


def test_untargeted_named_technique_does_not_damage_first_living_npc():
    alice = _living("Alice", "alice")
    bob = _living("Bob", "bob")
    tc = _tc(
        "I use Ember Lance",
        [alice, bob, _player()],
        is_combat=True,
        tech_name="ember-lance",
    )
    out = resolve_and_apply_combat_vitals(tc)
    assert alice["state"]["stats"]["hp"] == 40
    assert bob["state"]["stats"]["hp"] == 40
    assert not out.get("applied")


def test_named_target_among_two_npcs_damages_only_the_named_npc():
    alice = _living("Alice", "alice")
    bob = _living("Bob", "bob")
    tc = _tc(
        "I use Ember Lance on Bob.",
        [alice, bob, _player()],
        is_combat=True,
        tech_name="ember-lance",
    )
    out = resolve_and_apply_combat_vitals(tc)
    assert alice["state"]["stats"]["hp"] == 40
    assert bob["state"]["stats"]["hp"] < 40
    assert out.get("applied")
    assert out["applied"][0]["entity"] == "Bob"


def test_npc_catalog_technique_severity_is_not_always_medium():
    def _strike(action, catalog, *, hp=40, field="target"):
        victim = _living("Rook", "rook", hp)
        tc = _tc("wait", [_player(), _living("Alice", "alice"), victim], dpr_mode="combat")
        tc.state.techniques_catalog = catalog
        tc.parsed_decisions = {
            "actions": [
                {
                    "actor_name": "Alice",
                    "actor_id": "alice",
                    "action": action,
                    field: "Rook",
                }
            ]
        }
        resolve_and_apply_combat_vitals(tc)
        return victim["state"]["stats"]["hp"], (tc.diagnostics.get("python_vitals") or {}).get("applied") or []

    minor_hp, minor_applied = _strike(
        "uses Needle Jab on Rook",
        {
            "needle-jab": {
                "id": "needle-jab",
                "name": "Needle Jab",
                "mechanics": {"energy_cost": 5, "impact_severity": "minor"},
            }
        },
    )
    fatal_hp, fatal_applied = _strike(
        "uses World Ender on Rook",
        {
            "world-ender": {
                "id": "world-ender",
                "name": "World Ender",
                "mechanics": {"energy_cost": 40, "impact_severity": "fatal"},
            }
        },
    )
    plain_hp, plain_applied = _strike(
        "uses Shoulder Shove on Rook",
        {
            "shoulder-shove": {
                "id": "shoulder-shove",
                "name": "Shoulder Shove",
                "mechanics": {"energy_cost": 0},
            }
        },
    )
    assert 32 <= minor_hp <= 37
    assert fatal_hp == 0
    assert plain_hp == 40 and not plain_applied, "no damage level, no damage"
    assert minor_applied[0]["severity"] == "minor"
    assert fatal_applied[0]["severity"] == "fatal"
    punch_hp, punch_applied = _strike("punches Rook", {})
    assert punch_hp == 40 and not punch_applied


def test_a_technique_without_a_level_only_hurts_through_use():
    for by_command, hits in ((False, False), (True, True)):
        rook = _living("Rook", "rook")
        tc = _tc("I use Shoulder Shove on Rook.", [_player(), rook], is_combat=True, tech_name="shoulder-shove")
        tc.state.techniques_catalog = {
            "shoulder-shove": {"id": "shoulder-shove", "name": "Shoulder Shove", "mechanics": {"energy_cost": 0}}
        }
        tc.tech_by_command = by_command
        resolve_and_apply_combat_vitals(tc)
        hp = rook["state"]["stats"]["hp"]
        assert (20 <= hp <= 28) if hits else hp == 40


def test_a_named_punch_applies_no_python_hp():
    player = {
        "name": "Jordan",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    npc = {
        "name": "Ren Carver",
        "character_id": "ren",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    tc = _tc("I punch Ren Carver", [player, npc], dpr_mode="social")
    start = npc["state"]["stats"]["hp"]
    out = resolve_and_apply_combat_vitals(tc)
    assert not out.get("applied")
    assert npc["state"]["stats"]["hp"] == start
    assert out.get("skipped") == "not_combat"


def test_an_authored_none_severity_hurts_nobody():
    from engine.combat.turn_vitals import _technique_severity
    from engine.library_ops import get_technique
    from engine.technique_mechanics import normalize_mechanics

    catalog = {"ash-veil": {"id": "ash-veil", "mechanics": {"impact_severity": "none"}}}
    assert _technique_severity("ash-veil", catalog) == "none"
    assert normalize_mechanics({"impact_severity": "none"})["impact_severity"] == "none", "a Studio save keeps it"
    for tid in ("ash-veil", "caldera-sprint"):
        assert _technique_severity(tid, {tid: get_technique(tid)}) == "none"
