"""Lines in the prompts that contradicted each other, or the scene they were sent with."""

from engine.turn_history import speech_tags_as_quotes


def test_an_old_scene_shows_speech_as_quotes():
    stored = "Ren wipes the pan.\n<Ren Carver>Four a sack.</>\nKesh nods. <Guild Officer Kesh>Papers.</Guild Officer Kesh>"
    shown = speech_tags_as_quotes(stored)
    assert shown == 'Ren wipes the pan.\nRen Carver: "Four a sack."\nKesh nods. Guild Officer Kesh: "Papers."'
    # Cut out of a longer scene, one half of the pair may be missing.
    assert speech_tags_as_quotes("<Ren Carver>Four a sack.") == 'Ren Carver: "Four a sack.'
    assert speech_tags_as_quotes("Three if you smile.</>") == 'Three if you smile."'
    assert speech_tags_as_quotes("2 < 3, and 5 > 4.") == "2 < 3, and 5 > 4."


def test_a_reference_is_cut_between_words():
    from engine.referenced_entities import _trim

    text = "A long narrow lane of salt stalls under patched awnings beside the caldera rim"
    cut = _trim(text, 40)
    assert len(cut) <= 40 and cut.endswith("…")
    assert cut[:-1] in text and text[len(cut) - 1] == " "
    assert _trim("塩" * 50, 20) == "塩" * 19 + "…"


def test_the_ordinary_scene_rule_covers_more_than_talk():
    from engine.context.prompts.system import get_prompt_library_section

    rule = get_prompt_library_section("social")
    assert "already underway" not in rule
    assert "an attack or walks into danger, that comes first" in " ".join(rule.split())


def test_suggested_lines_get_no_narrator_rules_and_no_demo_names():
    from engine.player_suggest import build_suggest_prompt, build_suggest_system

    system = build_suggest_system({"player_name": "Dana", "markers": None})
    assert 'Marks this player uses: "..." around speech, *...* around actions' in system
    for wrong in ("NPC", "Ren", "Gate", "salt vials", "narration field"):
        assert wrong not in system
    seen = {"player_name": "Dana", "history": "<narrator_response>The ferry  is late.</narrator_response>"}
    assert "<opening>" not in build_suggest_prompt({**seen, "opening": "The ferry is late."})
    assert "<opening>" in build_suggest_prompt({**seen, "opening": "Rain over the harbour."})


def test_the_analyst_is_not_told_that_the_player_typed_a_marker():
    from engine.analyst.context import assemble_analyst_turn_message
    from engine.continuation import CONTINUATION_SENTINEL

    ctx = {"characters": [{"name": "Ren Carver"}], "history": []}
    text = assemble_analyst_turn_message("Dana", CONTINUATION_SENTINEL, "Ren sits down.", context=ctx)
    assert "__continue_scene__" not in text and "Ren sits down." in text
