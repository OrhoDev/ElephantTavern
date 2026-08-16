"""Named technique matching vs mundane hits."""

from types import SimpleNamespace

from engine.chat import apply_use_prefix, is_combat_move, is_narration_slash_prefix


def _ctx():
    state = SimpleNamespace(
        techniques={"ember-lance": {}, "ko": {}},
        techniques_catalog={
            "ember-lance": {"id": "ember-lance", "name": "Ember Lance"},
            "ko": {"id": "ko", "name": "KO"},
        },
    )
    return {"state_manager": state}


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
