"""Play profile — one adaptive full-engine default, plus Character DM isolation."""

from engine.play_profile import (
    PROFILE_ADAPTIVE,
    PROFILE_CASUAL,
    PROFILE_SIMULATION,
    apply_play_profile_to_context,
    base_systems_for_profile,
    default_token_economy_preset,
    merge_systems,
    normalize_play_profile,
)


def test_normalize_play_profile_stamps_adaptive():
    assert normalize_play_profile(None) == PROFILE_ADAPTIVE
    assert normalize_play_profile("bogus") == PROFILE_ADAPTIVE
    assert normalize_play_profile("SIMULATION") == PROFILE_ADAPTIVE
    assert normalize_play_profile(PROFILE_CASUAL) == PROFILE_ADAPTIVE
    assert normalize_play_profile(PROFILE_SIMULATION) == PROFILE_ADAPTIVE


def test_legacy_aliases_share_adaptive_systems():
    adaptive = base_systems_for_profile(PROFILE_ADAPTIVE)
    assert base_systems_for_profile(PROFILE_CASUAL) == adaptive
    assert base_systems_for_profile(PROFILE_SIMULATION) == adaptive
    assert adaptive["memory"] is True
    assert adaptive["analyst"] is True
    assert adaptive["analyst_fast_path"] is False
    assert adaptive["inventory"] is True
    assert adaptive["techniques"] is True
    assert adaptive["encounters"] is True
    assert adaptive["referenced_entities"] is True
    assert adaptive["referenced_entities_semantic"] is False


def test_character_dm_isolation_not_a_quality_mode():
    systems = base_systems_for_profile(PROFILE_ADAPTIVE, character_dm=True)
    assert systems["inventory"] is True
    assert systems["techniques"] is True
    assert systems["rules_validation"] is True
    assert systems["encounters"] is False
    assert systems["referenced_entities"] is False
    assert systems["referenced_entities_semantic"] is False


def test_merge_systems_respects_advanced_overrides():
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
    assert default_token_economy_preset(PROFILE_ADAPTIVE) == "off"
    assert default_token_economy_preset(PROFILE_CASUAL) == "off"
    assert default_token_economy_preset(PROFILE_SIMULATION) == "off"


def test_apply_play_profile_stamps_adaptive_on_context():
    ctx: dict = {}
    apply_play_profile_to_context(ctx, "simulation")
    assert ctx["play_profile"] == PROFILE_ADAPTIVE
    apply_play_profile_to_context(ctx, "casual")
    assert ctx["play_profile"] == PROFILE_ADAPTIVE
