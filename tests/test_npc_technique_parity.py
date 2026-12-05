"""NPC intent obeys the same technique gates as the player."""

from __future__ import annotations

from engine.pipeline import TurnContextState, TurnPipeline

_CATALOG = {
    "ember-lance": {
        "id": "ember-lance",
        "name": "Ember Lance",
        "mechanics": {"energy_cost": 20, "cooldown": 2},
    },
}


class _SM:
    techniques = {"ember-lance": {"id": "ember-lance", "name": "Ember Lance"}}
    techniques_catalog = _CATALOG
    config: dict = {}


def _npc(energy=50, techniques=("ember-lance",)):
    return {
        "name": "Rook",
        "base_techniques": list(techniques),
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": energy, "max_energy": 50},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
        },
    }


def _pipeline(npc):
    context = {
        "characters": [{"name": "Jordan", "state": {}}, npc],
        "user_character": "Jordan",
        "scene": "Gatehouse",
        "state_manager": _SM(),
    }
    pipe = TurnPipeline.__new__(TurnPipeline)
    pipe.tc = TurnContextState(user_input="", context=context, state=_SM())
    return pipe


def test_valid_npc_use_is_charged_like_the_player():
    npc = _npc()
    pipe = _pipeline(npc)
    plan = {"Rook": {"action": "unleashes Ember Lance", "beat": "pressing the attack"}}

    pipe._apply_npc_technique_rules(plan)

    assert npc["state"]["stats"]["energy"] == 30
    assert npc["state"]["cooldowns"]["ember-lance"] == 2
    assert plan["Rook"]["action"] == "unleashes Ember Lance"
    assert "npc_technique_rejections" not in pipe.tc.diagnostics


def test_blocked_npc_use_costs_nothing_and_is_stripped():
    npc = _npc()
    npc["state"]["cooldowns"]["ember-lance"] = 2
    pipe = _pipeline(npc)
    plan = {"Rook": {"action": "unleashes Ember Lance", "beat": "pressing the attack"}}

    pipe._apply_npc_technique_rules(plan)

    assert npc["state"]["stats"]["energy"] == 50
    assert plan["Rook"]["action"] != "unleashes Ember Lance"
    assert "beat" not in plan["Rook"]
    assert plan["Rook"]["blocked_technique"] == "ember-lance"
    rejections = pipe.tc.diagnostics["npc_technique_rejections"]
    assert rejections[0]["npc"] == "Rook"


def test_npc_without_the_technique_cannot_use_it():
    npc = _npc(techniques=())
    pipe = _pipeline(npc)
    plan = {"Rook": {"action": "unleashes Ember Lance"}}

    pipe._apply_npc_technique_rules(plan)

    assert npc["state"]["stats"]["energy"] == 50
    assert pipe.tc.diagnostics["npc_technique_rejections"]
    assert plan["Rook"]["action"] == "aborts the attack mid-motion and resets stance"


def test_invented_npc_technique_is_aborted_quietly():
    npc = _npc()
    pipe = _pipeline(npc)
    plan = {"Rook": {"action": "uses Crushing Fist on Kesh", "beat": "finisher"}}

    pipe._apply_npc_technique_rules(plan)

    assert npc["state"]["stats"]["energy"] == 50
    assert plan["Rook"]["action"] == "aborts the attack mid-motion and resets stance"
    assert "beat" not in plan["Rook"]
    assert plan["Rook"]["blocked_technique"] == "Crushing Fist"
    assert pipe.tc.diagnostics["npc_technique_rejections"][0]["reason"] == "unknown_technique"


def test_technique_rejection_warning_copy():
    from engine.technique_mechanics import (
        player_unknown_technique_warning,
        technique_rejection_warning,
    )

    unknown = technique_rejection_warning(
        actor="Retsu",
        technique="Crushing Fist",
        reason="unknown_technique",
    )
    assert unknown == (
        '⚠ Retsu tried "Crushing Fist", which isn\'t a known technique. Continue anyways?'
    )

    locked = technique_rejection_warning(
        actor="Rook",
        technique="ember-lance",
        reason="Rook cannot use Ember Lance (not unlocked).",
        catalog=_CATALOG,
    )
    assert "not unlocked" in locked
    assert "Ember Lance" in locked
    assert "Continue anyways?" in locked

    player = player_unknown_technique_warning("Crushing Fist")
    assert "isn't a known technique" in player
    assert "/use" in player


def test_blocked_technique_narrator_plan_omits_move_name():
    from engine.context import format_npc_decisions_for_narrator
    from engine.technique_mechanics import NPC_TECHNIQUE_ABORT_ACTION, NPC_TECHNIQUE_ABORT_NARRATOR_NOTE

    plan = {
        "Retsu": {
            "action": NPC_TECHNIQUE_ABORT_ACTION,
            "blocked_technique": "Crushing Fist",
        }
    }
    text = format_npc_decisions_for_narrator(plan)
    assert "Crushing Fist" not in text
    assert NPC_TECHNIQUE_ABORT_ACTION in text
    assert NPC_TECHNIQUE_ABORT_NARRATOR_NOTE in text
