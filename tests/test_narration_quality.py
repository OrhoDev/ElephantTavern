"""Narrator turn acceptance (min chars, salvage, truncated JSON)."""

import pytest

from engine.narration_quality import narration_turn_acceptance


def _ctx_normal():
    return {"session_prefs": {"narration_verbosity": "normal"}}


def test_ren_gives_fails_normal_tier():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="Ren gives",
        raw_response='{"narration": "Ren gives", "dialogue": []}',
        structured_diag={"mode": "repair_fallback"},
    )
    assert ok is False
    assert reason == "below_min_chars"


def test_complete_paragraph_passes():
    prose = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while Kesh checks the toll ledger and stamps the last chit. "
        "Ash drifts over the booths; the crowd breathes; the night feels "
        "wide open beyond the wall."
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=prose,
        raw_response='{"narration": "...", "dialogue": []}',
        parse_diag={"mode": "structured_spliced"},
        structured_diag={"mode": "structured"},
    )
    assert ok is True
    assert reason == ""


def test_truncated_json_fails():
    raw = '{"narration": "Ren delivers a single'
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="Ren delivers a single",
        raw_response=raw,
    )
    assert ok is False
    assert reason == "truncated_json"


def test_empty_narration_parse_error():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="",
        parse_diag={"error": "empty_narration"},
    )
    assert ok is False
    assert reason == "empty_narration"


def test_long_provider_error_is_not_accepted_as_prose():
    raw = (
        "[All providers failed for task 'narrator']\n"
        "Skipped: anthropic (not configured); openai (not configured); "
        + ("the night bell hasn't rung yet. " * 20)
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=raw,
        raw_response=raw,
    )
    assert ok is False
    assert reason == "provider_error"


def test_prose_incomplete_short_fragment():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="Ren gives",
        raw_response="plain prose Ren gives",
    )
    assert ok is False
    assert reason in ("below_min_chars", "prose_incomplete")


def test_plain_prose_passes_quality_gate_without_structured_diag():
    prose = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while Kesh checks the toll ledger and stamps the last chit. "
        "Ash drifts over the booths; the crowd breathes; the night feels "
        "wide open beyond the wall."
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=prose,
        raw_response=prose,
        parse_diag={"source": "plain_prose"},
    )
    assert ok is True
    assert reason == ""


def test_planning_dump_is_rejected():
    dump = (
        "We need to produce the next scene beat. Jordan did not speak aloud this "
        "turn; keep their voice silent. The scene is at Ember Market. Or the user "
        "action is a question, but Jordan didn't speak aloud."
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=dump,
        raw_response=dump + "\n<present>Roster Name</present>",
    )
    assert ok is False
    assert reason == "instruction_leak"


def test_placeholder_present_tag_is_rejected():
    prose = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while Kesh checks the toll ledger and stamps the last chit. "
        "Ash drifts over the booths; the crowd breathes; the night feels "
        "wide open beyond the wall."
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=prose,
        raw_response=prose + "\n<present>Roster Name</present>",
    )
    assert ok is False
    assert reason == "instruction_leak"


def test_safety_meta_leak_rejected():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="User Safety: safeResponse Safety: safe",
        raw_response="User Safety: safe\nResponse Safety: safe",
    )
    assert ok is False
    assert reason == "safety_meta_leak"


def test_verbatim_card_sample_is_rejected():
    prose = (
        "Mira keeps one hand on the crate and watches the stall lane. "
        "The noon crowd thins around the ember-salt trays while she waits. "
        "Ash drifts over the awning and the Guild bell stays quiet."
    )
    ok, reason = narration_turn_acceptance(
        {
            "session_prefs": {"narration_verbosity": "normal"},
            "user_character": "Jordan Reed",
            "characters": [
                {
                    "name": "Mira Ashford",
                    "example_dialogue": '{{char}}: "Guild rate\'s four. Take it or try the rim."',
                }
            ],
        },
        final_output=prose + " Guild rate's four. Take it or try the rim.",
        raw_response=prose,
        narration_segments=[
            {"type": "narration", "text": prose},
            {
                "type": "dialogue",
                "speaker": "Mira Ashford",
                "text": "Guild rate's four. Take it or try the rim.",
            },
        ],
        structured_diag={"mode": "structured"},
    )
    assert ok is False
    assert reason == "copied_example_dialogue"


def test_unclosed_speaker_tag_in_final_output_is_rejected():
    prose = (
        "Ren set the scale down and watched the lane. "
        "<Ren Carver>Fog gets thick after noon, and buyers still find the scale."
    )
    ok, reason = narration_turn_acceptance(
        {
            "session_prefs": {"narration_verbosity": "normal"},
            "characters": [{"name": "Ren Carver"}],
        },
        final_output=prose,
        raw_response=prose,
        narration_segments=[
            {"type": "narration", "text": "Ren set the scale down and watched the lane."},
            {
                "type": "dialogue",
                "speaker": "Ren Carver",
                "text": "Fog gets thick after noon, and buyers still find the scale.",
            },
        ],
        structured_diag={"mode": "tagged_prose"},
    )
    assert ok is False
    assert reason == "tagged_format_unparsed"


def test_above_max_chars_clamped_not_rejected():
    from engine.narration_pacing import narration_max_chars, truncate_prose_to_max_chars

    prose = "x" * 1201
    cap = narration_max_chars(_ctx_normal())
    trimmed = truncate_prose_to_max_chars(prose, cap)
    assert len(trimmed) <= cap
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=trimmed,
        raw_response=trimmed,
        parse_diag={"mode": "structured_spliced"},
        structured_diag={"mode": "structured"},
    )
    assert ok is True
    assert reason == ""


STORY = (
    "She nodded at the wick tray, still squared to the second upright, dark at the corners. The queue shuffled two "
    "places forward and stalled again, and the woman under the next awning wiped a board that was already clean."
)


@pytest.mark.parametrize("notes", ["No tag. The beat opened here, so no scene_update. Correct.\n\n", "Final version:\n\n"])
def test_a_reply_with_the_models_own_notes_is_rejected(notes):
    ok, reason = narration_turn_acceptance(
        _ctx_normal(), final_output=notes + STORY, raw_response=f"<scene_update>Ember Market</scene_update> {notes}{STORY}")
    assert (ok, reason) == (False, "instruction_leak")


def test_a_place_tag_and_ordinary_words_are_not_notes():
    prose = STORY + " \"Final version: forty bundles, no more.\""
    ok, reason = narration_turn_acceptance(
        _ctx_normal(), final_output=prose, raw_response=f"<scene_update>Ember Market</scene_update>\n{prose}")
    assert reason != "instruction_leak", reason
