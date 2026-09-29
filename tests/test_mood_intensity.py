"""Mood intensity clamp and analyst mood map helpers."""

from engine.analyst_attributes import (
    clamp_mood_transition,
    mood_same_tier,
    mood_tier,
    normalize_mood_label,
    prepare_mood_attribute_extraction,
    requires_validator_llm,
)
from engine.analyst_validate import _attribute_is_restated
from engine.ese_apply import apply_ese_ops


def test_mood_tier_ladder():
    assert mood_tier("calm") == 0
    assert mood_tier("irritated") == 1
    assert mood_tier("angry") == 2
    assert mood_tier("furious") == 3
    assert mood_tier("quietly furious") == 3


def test_clamp_blocks_calm_to_furious_jump():
    value, flag = clamp_mood_transition("furious", "calm")
    assert value == "irritated"
    assert flag == "mood_intensity_clamped"


def test_clamp_allows_one_step():
    value, flag = clamp_mood_transition("angry", "irritated")
    assert value == "angry"
    assert flag is None


def test_clamp_blank_prior_treats_as_calm():
    value, flag = clamp_mood_transition("furious", None)
    assert value == "irritated"
    assert flag == "mood_intensity_clamped"


def test_clamp_from_db_irritated_not_blank_prior():
    """Model null old_value must not apply when DB baseline is irritated."""
    value, flag = clamp_mood_transition("furious", "irritated")
    assert value == "angry"
    assert flag == "mood_intensity_clamped"


def test_softened_maps_to_tier_zero():
    canon, tier, flags = normalize_mood_label("softened")
    assert tier == 0
    assert canon == "softened"
    assert flags == []


def test_unknown_mood_snaps_with_flag():
    canon, tier, flags = normalize_mood_label("mildly peeved")
    assert "mood_label_snapped" in flags
    assert tier in (0, 1, 2, 3)
    assert canon


def test_annoyed_alias_same_tier_as_irritated():
    assert mood_same_tier("annoyed", "irritated")
    canon, _, _ = normalize_mood_label("annoyed")
    assert canon == "irritated"


def test_prepare_and_restated_maintain_irritated():
    ext = {
        "type": "attribute",
        "attribute": "status.mood",
        "entity": "Kim",
        "new_value": "annoyed",
        "old_value": None,
    }
    entity_state = {"status.mood": "irritated"}
    prepare_mood_attribute_extraction(ext, entity_state)
    assert ext["old_value"] == "irritated"
    assert ext["new_value"] == "irritated"
    assert _attribute_is_restated(ext, entity_state)


def test_mood_skips_validator_llm():
    assert not requires_validator_llm(
        {"type": "attribute", "attribute": "status.mood", "confidence": 0.95}
    )
    assert requires_validator_llm(
        {"type": "attribute", "attribute": "status.eye_color", "confidence": 0.95}
    )
    assert not requires_validator_llm(
        {"type": "attribute", "attribute": "location.current", "confidence": 0.95}
    )


def test_same_tier_different_label_is_restated():
    """Tier-1 wary vs DB irritated should not commit (maintain)."""
    ext = {
        "type": "attribute",
        "attribute": "status.mood",
        "new_value": "wary",
    }
    assert _attribute_is_restated(ext, {"status.mood": "irritated"})


def test_ese_apply_mood_unchanged_after_clamp():
    context = {"world_id": "standalone", "characters": [{"name": "Kim Pine", "id": 7}]}
    changes = [
        {
            "type": "attribute",
            "entity": "Kim Pine",
            "attribute": "status.mood",
            "new_value": "annoyed",
            "_db_old_value": "irritated",
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    out = apply_ese_ops(
        changes,
        context,
        session_id=1,
        turn_number=1,
        persist_changes=False,
    )
    assert changes[0].get("committed") is False
    assert changes[0].get("flag") == "mood_unchanged"


def test_restated_false_when_mood_key_missing_from_state():
    ext = {
        "type": "attribute",
        "attribute": "status.mood",
        "new_value": "irritated",
    }
    assert not _attribute_is_restated(ext, {})


def test_extractor_schema_lists_mood_tier_and_map():
    from engine.analyst_extract import run_extractor

    captured = {}

    def _ask(prompt, system, temperature=0.2, max_tokens=512, **kw):
        captured["prompt"] = prompt
        return '{"changes": []}', 0, 0, None

    run_extractor(
        "Banter.",
        '{"Kim Pine": {"status.mood": "irritated", "location.current": "Diner"}}',
        _ask,
        roster=["Kim Pine"],
        extraction_mode="social",
    )
    prompt = captured["prompt"]
    assert "status.mood=irritated (tier 1)" in prompt
    assert "MOOD LABELS" in prompt
    assert "tier 1:" in prompt
    assert "copy from Known Schema" in prompt.lower() or "Known Schema" in prompt
