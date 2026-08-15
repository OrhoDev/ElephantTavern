"""Play profile defaults — Casual flagship vs Simulation author lab."""

from engine.play_profile import (
    PROFILE_CASUAL,
    PROFILE_SIMULATION,
    base_systems_for_profile,
    default_token_economy_preset,
    merge_systems,
    normalize_play_profile,
)


def test_normalize_play_profile_defaults_to_casual():
    assert normalize_play_profile(None) == PROFILE_CASUAL
    assert normalize_play_profile("bogus") == PROFILE_CASUAL
    assert normalize_play_profile("SIMULATION") == PROFILE_SIMULATION


def test_casual_flagship_systems():
    systems = base_systems_for_profile(PROFILE_CASUAL)
    assert systems["memory"] is True
    assert systems["analyst"] is True
    assert systems["analyst_fast_path"] is False
    assert systems["referenced_entities"] is True
    assert systems["referenced_entities_semantic"] is False


def test_character_dm_disables_lane_r():
    systems = base_systems_for_profile(PROFILE_CASUAL, character_dm=True)
    assert systems["referenced_entities"] is False
    assert systems["referenced_entities_semantic"] is False


def test_merge_systems_respects_overrides():
    merged = merge_systems(
        PROFILE_CASUAL,
        {"memory": False, "analyst_fast_path": True},
    )
    assert merged["memory"] is False
    assert merged["analyst_fast_path"] is True
    assert merged["referenced_entities"] is True


def test_semantic_forced_off_when_lane_r_off():
    merged = merge_systems(
        PROFILE_SIMULATION,
        {"referenced_entities": False, "referenced_entities_semantic": True},
    )
    assert merged["referenced_entities_semantic"] is False


def test_default_token_economy_off():
    assert default_token_economy_preset(PROFILE_CASUAL) == "off"
    assert default_token_economy_preset(PROFILE_SIMULATION) == "off"
