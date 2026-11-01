"""Named technique matching vs mundane hits; NPC-directed orders."""

from types import SimpleNamespace

from engine.chat import (
    apply_use_prefix,
    is_combat_move,
    is_narration_slash_prefix,
    resolve_directed_technique_order,
)
from engine.technique_mechanics import technique_use_blocker


def _ctx(*, with_mira: bool = False, jordan_knows: bool = False):
    state = SimpleNamespace(
        techniques={
            "ember-lance": {},
            "caldera-sprint": {},
            "ko": {},
        },
        techniques_catalog={
            "ember-lance": {"id": "ember-lance", "name": "Ember Lance"},
            "caldera-sprint": {"id": "caldera-sprint", "name": "Caldera Sprint"},
            "ko": {"id": "ko", "name": "KO"},
        },
    )
    jordan = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "base_techniques": ["ember-lance"] if jordan_knows else [],
        "state": {"unlocked_techniques": [], "stats": {"energy": 100}},
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "base_techniques": ["caldera-sprint", "ember-lance", "ash-veil"],
        "state": {"unlocked_techniques": [], "stats": {"energy": 100}},
    }
    chars = [jordan]
    if with_mira:
        chars.append(mira)
    return {
        "state_manager": state,
        "user_character": "jordan_reed",
        "persona_id": "jordan_reed",
        "characters": chars,
    }


def test_cooldown_does_not_block_the_turn():
    import asyncio

    from engine.pipeline.turn import TurnContextState
    from engine.pipeline.turn_combat import CombatStages

    class Stage(CombatStages):
        pass

    ctx = _ctx(jordan_knows=True)
    jordan = ctx["characters"][0]
    jordan["state"]["cooldowns"] = {"ember-lance": 2}
    jordan["state"]["stats"]["energy"] = 50
    ctx["state_manager"].config = {}
    stage = Stage()
    stage.tc = TurnContextState(
        user_input="I fire Ember Lance at the gate.",
        context=ctx,
        state=ctx["state_manager"],
    )
    asyncio.run(stage._stage_combat_math())
    assert stage.tc.early_exit is False
    assert stage.tc.result is None
    assert jordan["state"]["stats"]["energy"] == 50
    reason = stage.tc.diagnostics["player_technique_rejection"]["reason"]
    assert "cooldown" in reason


def test_disabled_techniques_do_not_block_the_turn():
    import asyncio

    from engine.pipeline.turn import TurnContextState
    from engine.pipeline.turn_combat import CombatStages

    class Stage(CombatStages):
        pass

    ctx = _ctx(jordan_knows=True)
    ctx["systems"] = {"techniques": False}
    ctx["state_manager"].config = {}
    stage = Stage()
    stage.tc = TurnContextState(
        user_input="I fire Ember Lance at the gate.",
        context=ctx,
        state=ctx["state_manager"],
    )
    asyncio.run(stage._stage_combat_math())
    assert stage.tc.early_exit is False
    assert stage.tc.diagnostics["player_technique_skipped"] == "techniques_disabled"
    assert stage.tc.is_combat is False


def test_punch_is_not_a_named_technique():
    hit, tech = is_combat_move("I punch him in the jaw.", _ctx())
    assert hit is False
    assert tech is None


def test_name_in_prose_matches_word_boundary():
    hit, tech = is_combat_move("I fire Ember Lance at the gate.", _ctx())
    assert hit is True
    assert tech == "ember-lance"


def test_substring_does_not_match_inside_other_words():
    hit, tech = is_combat_move("I remember the market.", _ctx())
    assert hit is False


def test_short_id_does_not_match_as_substring():
    hit, tech = is_combat_move("I look around.", _ctx())
    assert hit is False


def test_use_prefix_matches_and_rewrites():
    line, tid = apply_use_prefix('/use Ember Lance at Kesh', _ctx())
    assert tid == "ember-lance"
    assert line == "I use Ember Lance at Kesh."


def test_use_quoted_name():
    line, tid = apply_use_prefix('/use "Ember Lance"', _ctx())
    assert tid == "ember-lance"
    assert line == "I use Ember Lance."


def test_use_is_a_play_turn_not_a_command_exit():
    assert is_narration_slash_prefix("/use Ember Lance") is True
    assert is_narration_slash_prefix("/ooc ignore her") is True
    assert is_narration_slash_prefix("/damage 10 Kesh") is False


def test_directed_order_to_mira_is_not_player_self_use():
    ctx = _ctx(with_mira=True)
    line = (
        "If he gets up again, I tell Mira to use Caldera Sprint and put distance "
        "between us and the Chapel street."
    )
    directed = resolve_directed_technique_order(line, ctx)
    assert directed is not None
    npc, tech = directed
    assert "mira" in npc.lower()
    assert tech == "caldera-sprint"
    # Player would still be denied if falsely charged — prove unlock gate.
    jordan = ctx["characters"][0]
    assert technique_use_blocker(jordan, "caldera-sprint", catalog=ctx["state_manager"].techniques_catalog)


def test_first_person_use_is_not_directed_order():
    ctx = _ctx(with_mira=True)
    assert resolve_directed_technique_order("I use Caldera Sprint.", ctx) is None
    assert resolve_directed_technique_order("/use Caldera Sprint", ctx) is None


def test_player_self_fire_still_combat_not_directed():
    ctx = _ctx(with_mira=True, jordan_knows=True)
    line = "I fire Ember Lance at the gate."
    assert resolve_directed_technique_order(line, ctx) is None
    hit, tech = is_combat_move(line, ctx)
    assert hit is True
    assert tech == "ember-lance"
