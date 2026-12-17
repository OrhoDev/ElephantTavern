"""Analyst LLM call reduction tests."""

from engine.analyst import execute_analyst_pipeline, run_extractor
from engine.pipeline import (
    _should_skip_analyst,
    _turn_has_material_state_signal,
)


def _narr_pad(text: str, min_len: int = 220) -> str:
    out = str(text or "").strip()
    pad = " The scene keeps moving; small details anchor the moment in place."
    while len(out) < min_len:
        out += pad
    return out


def test_analyst_not_skipped_by_default():
    """Material turns still reach the analyst unless a skip gate fires."""
    skip, reason = _should_skip_analyst({"analyst": True}, material_change=True)
    assert skip is False
    assert reason == "analyst_enabled"


def test_opt_in_fast_path_does_not_skip():
    skip, reason = _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        fast_path_eligible=True,
        material_change=True,
    )
    assert skip is False
    assert reason == "analyst_enabled"


def test_stable_social_turn_skips_analyst():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        material_change=False,
        social_speech_only=True,
    )
    assert skip is True
    assert reason == "stable_turn"


def test_opt_in_fast_path_skips_speech_only():
    skip, reason = _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        social_speech_only=True,
    )
    assert skip is True
    assert reason == "social_take_speech"


def test_empty_fast_path_line_skips_on_stable_turn():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        fast_path_eligible=True,
        material_change=False,
    )
    assert skip is True
    assert reason == "stable_turn"


def test_continuation_turn_still_runs_analyst():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        continuation_turn=True,
    )
    assert skip is False
    assert reason == "analyst_enabled"


def test_material_cue_still_extracts():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        material_change=True,
        social_speech_only=False,
    )
    assert skip is False
    assert reason == "analyst_enabled"


def test_command_mode_skips_analyst():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        command_mode=True,
    )
    assert skip is True
    assert reason == "command_mode"


def test_strict_keeps_analyst_on_despite_stable_turn():
    skip, reason = _should_skip_analyst(
        {"analyst": True, "analyst_strict": True},
        material_change=False,
        fast_path_eligible=True,
    )
    assert skip is False
    assert reason == "analyst_strict"


def test_material_signal_ignores_never_quite_leaves():
    hit, reason = _turn_has_material_state_signal(
        user_input="I sit on the couch playing a game.",
        narration=(
            "A streetcar hisses in the distance and never quite leaves the city's edge. "
            "Ren stays on the couch."
        ),
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is False
    assert reason == "stable_turn"


def test_material_signal_detects_clear_beat_and_skips_banter():
    hit, reason = _turn_has_material_state_signal(
        user_input="I wait.",
        narration="Ren listened to the rain. The radiator knocked once.",
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is False
    assert reason == "stable_turn"

    hit, reason = _turn_has_material_state_signal(
        user_input="We're going?",
        narration="Ren slammed the door. [[D1:Ren]]",
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is False
    assert reason == "material_cue_uncorroborated"

    hit, reason = _turn_has_material_state_signal(
        user_input="We're going?",
        narration=_narr_pad("Ren grabbed her coat and headed for the door."),
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is True
    assert reason == "material_cue"

    hit, reason = _turn_has_material_state_signal(
        user_input="I swing.",
        narration="The blow landed.",
        diagnostics={"dpr": {"mode": "combat"}},
    )
    assert hit is True
    assert reason == "combat_mode"


def test_material_signal_detects_explicit_time_skip_language():
    hit, reason = _turn_has_material_state_signal(
        user_input=(
            '"Alright, alright. No salads, got it."\n'
            "With that, Jordan and Ren spend the week as usual, preparing themselves for Saturday."
        ),
        narration=_narr_pad("The work week stretches out."),
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is True
    assert reason == "material_cue"

    hit, reason = _turn_has_material_state_signal(
        user_input="Three days later, they meet again.",
        narration=_narr_pad("The apartment is quieter."),
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is True
    assert reason == "material_cue"


def test_material_signal_detects_enter_travel():
    hit, reason = _turn_has_material_state_signal(
        user_input="Whatever you say, man. We're close anyways.\n*Ren and I enter the burger joint.*",
        narration=_narr_pad("The bell above the diner door jingled."),
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is True
    assert reason == "material_cue"


def test_material_signal_detects_trek_to_hospital():
    hit, reason = _turn_has_material_state_signal(
        user_input=(
            "*Once I'm finished with my morning routine, which includes eating breakfast, "
            "getting dressed and whatnot, I head out the door and start my trek to the hospital.*"
        ),
        narration="",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Kitchen"},
    )
    assert hit is False
    assert reason == "material_cue_uncorroborated"


def test_material_signal_ignores_bathroom_and_door_inside_site():
    hit, reason = _turn_has_material_state_signal(
        user_input="*I go to the bathroom.*",
        narration="Ren stays in the booth.",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Burger joint"},
    )
    assert hit is False
    assert reason == "stable_turn"

    hit, reason = _turn_has_material_state_signal(
        user_input="*Jordan goes to the door.*",
        narration="The diner door is right there.",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Burger joint"},
    )
    assert hit is False
    assert reason == "stable_turn"


def test_material_signal_ignores_same_site_booth_and_diner_nouns():
    hit, reason = _turn_has_material_state_signal(
        user_input="Noted. Dig in.",
        narration="Ren sits in the booth. The diner fridge hums.",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Burger joint"},
    )
    assert hit is False
    assert reason == "stable_turn"


def test_material_signal_ignores_eating_and_look_collocations():
    hit, reason = _turn_has_material_state_signal(
        user_input="Noted. Dig in.",
        narration="Ren took a bite and gave him a look. She agreed.",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Burger joint"},
    )
    assert hit is False
    assert reason == "stable_turn"


def test_material_signal_bar_is_not_the_diner():
    hit, reason = _turn_has_material_state_signal(
        user_input="*We walk to the bar.*",
        narration=_narr_pad("The bartender looks up."),
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Burger joint"},
    )
    assert hit is True
    assert reason in ("material_cue", "place_shift")


def test_material_signal_ignores_invitation_next_week():
    hit, reason = _turn_has_material_state_signal(
        user_input=(
            "Ren, would you like to go to a restaurant next week? Maybe...Thursday? "
            "I should be free on Thursday."
        ),
        narration="Ren stops mid-stroke and looks at him.",
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is False
    assert reason == "stable_turn"


def test_social_extractor_prompt_requires_clear_mood_beat():
    captured = {}

    def _ask(prompt, system, temperature=0.2, max_tokens=512, **kw):
        captured["prompt"] = prompt
        captured.update(kw)
        return '{"changes": []}', 0, 0, None

    run_extractor(
        "Ren listens to the rain.",
        '{"Ren Carver": {"status.mood": "guarded"}}',
        _ask,
        roster=["Ren Carver"],
        extraction_mode="social",
    )
    prompt = captured["prompt"]
    assert "do not emit status.mood" in prompt.lower()
    assert "tone stays in the prose" in prompt.lower()
    assert '"new_value": "furious"' not in prompt
    assert "macro-site" in prompt.lower() or "macro-scale" in prompt.lower()
    assert "doorways" in prompt.lower()
    assert "signs" in prompt.lower()


def test_deferred_stable_social_skips_analyst():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        material_change=False,
        deferred=True,
    )
    assert skip is True
    assert reason == "stable_turn"


def test_deferred_strict_still_extracts_stable_turn():
    skip, reason = _should_skip_analyst(
        {"analyst": True, "analyst_strict": True},
        material_change=False,
        deferred=True,
    )
    assert skip is False
    assert reason == "analyst_strict"


def test_deferred_material_turn_still_extracts():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        material_change=True,
        deferred=True,
    )
    assert skip is False
    assert reason == "analyst_enabled"


def test_analyst_extractor_only_unless_strict():
    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append("extract" if "Extract durable" in prompt else "validate")
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Mira", "attribute": "status.mood", "new_value": "calm", "confidence": 0.7},'
                '{"type": "relation", "subject": "Mira", "predicate": "trusts", "object": "Jordan", "confidence": 0.7}'
                "]}",
                0,
                0,
                "",
            )
        return '{"validations": [{"id": 0, "status": "clean"}, {"id": 1, "status": "clean"}]}', 0, 0, ""

    ctx = {
        "scene": "Tavern",
        "characters": [{"name": "Mira"}, {"name": "Jordan"}],
        "turn_count": 2,
        "memory_session_id": "1",
        "systems": {},
    }
    out = execute_analyst_pipeline("Mira smiles at Jordan.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "success"
    assert calls == ["extract"]

    calls.clear()
    ctx["systems"] = {"analyst_strict": True}
    out = execute_analyst_pipeline("Mira smiles at Jordan.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "success"
    assert calls == ["extract", "validate"]


def test_player_mood_is_dropped_npc_mood_commits():
    calls = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            calls.append("extract")
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Jordan", "attribute": "status.mood", "new_value": "anxious", "confidence": 0.95},'
                '{"type": "attribute", "entity": "Ren Carver", "attribute": "status.mood", "new_value": "irritated", "confidence": 0.9}'
                "]}",
                0,
                0,
                "",
            )
        calls.append("validate")
        return '{"validations": [{"id": 0, "status": "clean"}]}', 0, 0, ""

    ctx = {
        "scene": "Street",
        "characters": [
            {"name": "Jordan", "is_player": True, "character_id": "jack"},
            {"name": "Ren Carver"},
        ],
        "user_character": "Jordan",
        "turn_count": 2,
        "memory_session_id": "1",
    }
    out = execute_analyst_pipeline("Jordan stamps his feet in the cold.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "skipped"
    assert (out.get("extractions") or []) == []
    assert calls[0] == "extract"


def test_extractor_only_skips_when_no_changes():
    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append("analyst")
        return '{"changes": []}', 0, 0, ""

    out = execute_analyst_pipeline(
        "The sky is blue.",
        {"scene": "field", "characters": [], "turn_count": 1, "memory_session_id": "1"},
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "skipped"
    assert out.get("classification", {}).get("state_relevant") is False
    assert len(calls) == 1
