"""NPC-directed catalog orders commit even when the intent LLM is skipped."""

import asyncio
from types import SimpleNamespace

from engine.combat.turn_vitals import resolve_and_apply_combat_vitals
from engine.pipeline import TurnContextState, TurnPipeline
from engine.pipeline.dpr import _apply_dpr_to_context, _should_skip_intent
from engine.pipeline.turn_post_sync import append_technique_used_event


_CATALOG = {
    "ember-lance": {
        "id": "ember-lance",
        "name": "Ember Lance",
        "mechanics": {"energy_cost": 20, "cooldown": 2, "impact_severity": "major"},
    },
    "ash-veil": {
        "id": "ash-veil",
        "name": "Ash Veil",
        "mechanics": {"energy_cost": 10, "cooldown": 1, "impact_severity": "minor"},
    },
}


def _state():
    return SimpleNamespace(
        techniques={"ember-lance": {}, "ash-veil": {}},
        techniques_catalog=_CATALOG,
        config={},
    )


def _person(name, cid, *, player=False, techniques=(), energy=50, hp=40):
    row = {
        "name": name,
        "character_id": cid,
        "base_techniques": list(techniques),
        "state": {
            "stats": {"hp": hp, "max_hp": hp, "energy": energy, "max_energy": energy},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }
    if player:
        row["is_player"] = True
    return row


def _pipe(line, characters, *, systems=None):
    state = _state()
    context = {
        "characters": characters,
        "user_character": "jordan",
        "persona_id": "jordan",
        "scene": "Chapel street",
        "state_manager": state,
        "systems": systems if systems is not None else {"techniques": True},
        "event_log": [],
        "turn_count": 4,
    }
    pipe = TurnPipeline.__new__(TurnPipeline)
    pipe.tc = TurnContextState(
        user_input=line,
        raw_user_input=line,
        context=context,
        state=state,
    )
    return pipe


def _cast(*, with_alice=True, mira_techs=("ember-lance", "ash-veil"), jordan_techs=()):
    jordan = _person("Jordan Reed", "jordan", player=True, techniques=jordan_techs, hp=100)
    mira = _person("Mira Ashford", "mira", techniques=mira_techs, hp=40)
    alice = _person("Alice", "alice", hp=40)
    chars = [alice, mira, jordan] if with_alice else [mira, jordan]
    return chars, mira, alice, jordan


def test_directed_order_charges_when_intent_is_skipped_for_one_npc():
    chars, mira, _alice, jordan = _cast(with_alice=False)
    line = "Tell Mira to use Ember Lance."
    pipe = _pipe(line, chars)
    asyncio.run(pipe._stage_combat_math())

    assert mira["state"]["stats"]["energy"] == 30
    assert mira["state"]["cooldowns"]["ember-lance"] == 2
    assert jordan["state"]["stats"]["energy"] == 50
    assert pipe.tc.is_combat is True
    assert not pipe.tc.tech_name
    directive = pipe.tc.diagnostics["technique_directive"]
    assert directive["committed"] is True
    assert directive["npc"] == "Mira Ashford"
    assert directive["tech"] == "ember-lance"
    assert pipe.tc.parsed_decisions is None

    dpr = _apply_dpr_to_context(pipe.tc)
    assert dpr["is_combat_move"] is True
    skip, reason = _should_skip_intent(pipe.tc)
    assert skip is True
    assert reason == "single_npc_no_coordination"

    log = []
    append_technique_used_event(pipe.tc, log, 4)
    assert log == [
        {
            "turn": 4,
            "type": "technique_used",
            "character": "Mira Ashford",
            "detail": "ember-lance",
            "timestamp": log[0]["timestamp"],
        }
    ]
    assert "hold their positions" not in str(pipe.tc.npc_decisions).lower()


def test_untargeted_directed_order_does_not_damage_the_first_living_npc():
    chars, mira, alice, jordan = _cast(with_alice=True)
    pipe = _pipe("Tell Mira to use Ember Lance.", chars)
    asyncio.run(pipe._stage_combat_math())
    out = resolve_and_apply_combat_vitals(pipe.tc)

    assert mira["state"]["stats"]["energy"] == 30
    assert alice["state"]["stats"]["hp"] == 40
    assert mira["state"]["stats"]["hp"] == 40
    assert jordan["state"]["stats"]["hp"] == 100
    assert not out.get("applied")


def test_directed_order_damages_the_named_target_only():
    chars, mira, alice, _jordan = _cast(with_alice=True)
    pipe = _pipe("Tell Mira to use Ember Lance on Alice.", chars)
    asyncio.run(pipe._stage_combat_math())
    out = resolve_and_apply_combat_vitals(pipe.tc)

    assert 0 <= alice["state"]["stats"]["hp"] <= 15
    assert mira["state"]["stats"]["hp"] == 40
    assert out["applied"][0]["entity"] == "Alice"
    assert out["applied"][0]["severity"] == "major"
    assert out["applied"][0]["source"] == "npc_directive"
    assert out["applied"][0]["actor"] == "Mira Ashford"


def test_same_directed_use_is_not_charged_twice_when_intent_runs():
    chars, mira, _alice, _jordan = _cast(with_alice=True)
    pipe = _pipe("Tell Mira to use Ember Lance on Alice.", chars)
    asyncio.run(pipe._stage_combat_math())
    plan = {"Mira Ashford": {"action": "unleashes Ember Lance", "beat": "pressing the attack"}}

    pipe._apply_npc_technique_rules(plan)

    assert mira["state"]["stats"]["energy"] == 30
    assert mira["state"]["cooldowns"]["ember-lance"] == 2
    assert plan["Mira Ashford"]["action"] == "unleashes Ember Lance"
    assert "npc_technique_rejections" not in pipe.tc.diagnostics

    other = {"Mira Ashford": {"action": "uses Ash Veil", "beat": "covering the lane"}}
    pipe._apply_npc_technique_rules(other)
    assert mira["state"]["stats"]["energy"] == 20
    assert mira["state"]["cooldowns"]["ash-veil"] == 1
    assert other["Mira Ashford"]["action"] == "uses Ash Veil"


def test_blocked_directed_order_does_not_commit_or_invent_a_hold():
    chars, mira, alice, jordan = _cast(with_alice=True)
    mira["state"]["cooldowns"]["ember-lance"] = 2
    pipe = _pipe("Tell Mira to use Ember Lance on Alice.", chars)
    asyncio.run(pipe._stage_combat_math())

    assert mira["state"]["stats"]["energy"] == 50
    assert jordan["state"]["stats"]["energy"] == 50
    assert pipe.tc.is_combat is False
    assert pipe.tc.diagnostics["technique_directive"]["committed"] is False
    assert "cooldown" in pipe.tc.diagnostics["npc_technique_rejections"][0]["reason"]
    assert pipe.tc.parsed_decisions is None
    assert pipe.tc.npc_decisions == ""

    dpr = _apply_dpr_to_context(pipe.tc)
    assert dpr["is_combat_move"] is False
    out = resolve_and_apply_combat_vitals(pipe.tc)
    assert alice["state"]["stats"]["hp"] == 40
    assert not out.get("applied")


def test_self_use_still_charges_the_player_only():
    chars, mira, _alice, jordan = _cast(
        with_alice=False,
        jordan_techs=("ember-lance",),
    )
    pipe = _pipe("/use Ember Lance", chars)
    asyncio.run(pipe._stage_combat_math())

    assert jordan["state"]["stats"]["energy"] == 30
    assert jordan["state"]["cooldowns"]["ember-lance"] == 2
    assert mira["state"]["stats"]["energy"] == 50
    assert "cooldowns" not in mira["state"] or mira["state"]["cooldowns"] == {}
    assert pipe.tc.is_combat is True
    assert pipe.tc.tech_name == "ember-lance"
    assert "technique_directive" not in pipe.tc.diagnostics

    log = []
    append_technique_used_event(pipe.tc, log, 4)
    assert log[0]["character"] == "jordan"
    assert log[0]["detail"] == "ember-lance"


def test_disabled_techniques_do_not_charge_a_directed_order():
    chars, mira, _alice, _jordan = _cast(with_alice=False)
    pipe = _pipe(
        "Tell Mira to use Ember Lance.",
        chars,
        systems={"techniques": False},
    )
    asyncio.run(pipe._stage_combat_math())
    assert mira["state"]["stats"]["energy"] == 50
    assert pipe.tc.is_combat is False
    assert pipe.tc.diagnostics["player_technique_skipped"] == "techniques_disabled"
    assert "npc_technique_charges" not in pipe.tc.diagnostics
