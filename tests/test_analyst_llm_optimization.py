"""Analyst LLM call reduction tests."""

from engine.analyst import execute_analyst_pipeline, run_extractor
from engine.pipeline import (
    _should_skip_analyst,
    _turn_has_material_state_signal,
)


def test_analyst_not_skipped_by_default():
    """Material turns still reach the analyst unless a skip gate fires."""
    skip, reason = _should_skip_analyst({"analyst": True}, material_change=True)
    assert skip is False
    assert reason == "analyst_enabled"


def test_opt_in_fast_path_skips_before_extractor():
    skip, reason = _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        fast_path_eligible=True,
        material_change=True,
    )
    assert skip is True
    assert reason == "opt_in_fast_path"


def test_stable_turn_skips_analyst_without_material_change():
    skip, reason = _should_skip_analyst(
        {"analyst": True},
        material_change=False,
    )
    assert skip is True
    assert reason == "no_material_change"


def test_strict_keeps_analyst_on_despite_stable_turn():
    skip, reason = _should_skip_analyst(
        {"analyst": True, "analyst_strict": True},
        material_change=False,
        fast_path_eligible=True,
    )
    assert skip is False
    assert reason == "analyst_strict"


def test_material_signal_detects_clear_beat_and_skips_banter():
    hit, reason = _turn_has_material_state_signal(
        user_input="I wait.",
        narration="Kim listened to the rain. The radiator knocked once.",
        diagnostics={"dpr": {"mode": "social"}},
    )
    assert hit is False
    assert reason == "stable_turn"

    hit, reason = _turn_has_material_state_signal(
        user_input="We're going?",
        narration="Kim slammed the door. [[D1:Kim]]",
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


def test_social_extractor_prompt_requires_clear_mood_beat():
    captured = {}

    def _ask(prompt, system, temperature=0.2, max_tokens=512):
        captured["prompt"] = prompt
        return '{"changes": []}', 0, 0, None

    run_extractor(
        "Kim listens to the rain.",
        '{"Kim Pine": {"status.mood": "guarded"}}',
        _ask,
        roster=["Kim Pine"],
        extraction_mode="social",
    )
    prompt = captured["prompt"]
    assert "clear emotional beat" in prompt
    assert "omit mood" in prompt
    assert "furious" in prompt  # clear-beat example, not mild "annoyed"


def test_analyst_one_extractor_plus_one_bulk_validator():
    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append("extract" if "Extract durable" in prompt else "validate")
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Mira", "attribute": "status.mood", "new_value": "calm", "confidence": 0.7},'
                '{"type": "relation", "subject": "Mira", "predicate": "trusts", "object": "Jack", "confidence": 0.7}'
                "]}",
                0,
                0,
                "",
            )
        return '{"validations": [{"id": 0, "status": "clean"}, {"id": 1, "status": "clean"}]}', 0, 0, ""

    ctx = {
        "scene": "Tavern",
        "characters": [{"name": "Mira"}, {"name": "Jack"}],
        "turn_count": 2,
        "memory_session_id": "1",
    }
    out = execute_analyst_pipeline("Mira smiles at Jack.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "success"
    assert calls == ["extract", "validate"]
