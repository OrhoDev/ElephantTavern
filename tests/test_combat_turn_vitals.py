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
        user_character="jack",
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
        "character_id": "jack",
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
        "character_id": "jack",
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


def test_a_named_punch_applies_no_python_hp():
    player = {
        "name": "Jordan",
        "character_id": "jack",
        "type": "persona",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    npc = {
        "name": "Ren Carver",
        "character_id": "kim",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    tc = _tc("I punch Ren Carver", [player, npc], dpr_mode="social")
    start = npc["state"]["stats"]["hp"]
    out = resolve_and_apply_combat_vitals(tc)
    assert not out.get("applied")
    assert npc["state"]["stats"]["hp"] == start
    assert out.get("skipped") == "not_combat"
