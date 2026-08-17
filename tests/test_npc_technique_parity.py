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
        "characters": [{"name": "Jack", "state": {}}, npc],
        "user_character": "Jack",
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
