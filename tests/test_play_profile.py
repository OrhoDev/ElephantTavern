"""Play profile — adaptive defaults, core force, supplemental patches."""

from engine.play_profile import (
    CORE_SYSTEM_KEYS,
    PROFILE_ADAPTIVE,
    PROFILE_CASUAL,
    PROFILE_SIMULATION,
    apply_play_profile_to_context,
    base_systems_for_profile,
    defer_analyst_for_systems,
    enable_strict_analyst_runtime,
    merge_systems,
    normalize_play_profile,
    patch_live_systems,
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
    assert adaptive["analyst_strict"] is False
    assert adaptive["inventory"] is True
    assert adaptive["techniques"] is True
    assert adaptive["encounters"] is True
    assert "agendas" not in adaptive
    assert adaptive["referenced_entities"] is True
    assert adaptive["referenced_entities_semantic"] is True
    assert adaptive["social_stage"] is True


def test_character_dm_isolation_not_a_quality_mode():
    systems = base_systems_for_profile(PROFILE_ADAPTIVE, character_dm=True)
    assert systems["inventory"] is True
    assert systems["techniques"] is True
    assert systems["rules_validation"] is True
    assert systems["analyst"] is True
    assert systems["memory"] is True
    assert systems["encounters"] is False
    assert systems["referenced_entities"] is True
    assert systems["referenced_entities_semantic"] is True


def test_merge_systems_forces_cores_on():
    merged = merge_systems(
        PROFILE_CASUAL,
        {
            "memory": False,
            "analyst": False,
            "referenced_entities": False,
            "referenced_entities_semantic": False,
            "analyst_fast_path": True,
        },
    )
    for key in CORE_SYSTEM_KEYS:
        assert merged[key] is True
    assert merged["analyst_fast_path"] is True


def test_merge_systems_respects_supplemental_overrides():
    merged = merge_systems(
        PROFILE_ADAPTIVE,
        {"inventory": False, "npc_intent": False, "story_choices": True},
    )
    assert merged["inventory"] is False
    assert merged["inventory_emergent"] is False
    assert merged["npc_intent"] is False
    assert merged["story_choices"] is True
    assert merged["memory"] is True


def test_merge_systems_accepts_encounter_tuning_ints():
    """Deploy panel sends encounter caps as integers, not bool flags."""
    merged = merge_systems(
        PROFILE_ADAPTIVE,
        {
            "encounters": True,
            "encounter_max_arrivals": 1,
            "encounter_cooldown_turns": 12,
        },
    )
    assert merged["encounter_max_arrivals"] == 1
    assert merged["encounter_cooldown_turns"] == 12


def test_patch_live_systems_allowlist_and_cores():
    current = merge_systems(PROFILE_ADAPTIVE, {"inventory": True})
    patched = patch_live_systems(
        current,
        {
            "inventory": False,
            "memory": False,
            "referenced_entities_semantic": False,
            "scene_plan": True,
            "encounter_max_arrivals": 3,
        },
    )
    assert patched["inventory"] is False
    assert patched["scene_plan"] is True
    assert patched["encounter_max_arrivals"] == 3
    for key in CORE_SYSTEM_KEYS:
        assert patched[key] is True


def test_patch_live_systems_character_dm_forces_encounters_off():
    patched = patch_live_systems(
        {"encounters": True, "inventory": True},
        {"encounters": True},
        character_dm=True,
    )
    assert patched["encounters"] is False
    assert patched["memory"] is True


def test_apply_play_profile_stamps_adaptive_on_context():
    ctx: dict = {}
    apply_play_profile_to_context(ctx, "simulation")
    assert ctx["play_profile"] == PROFILE_ADAPTIVE
    apply_play_profile_to_context(ctx, "casual")
    assert ctx["play_profile"] == PROFILE_ADAPTIVE


def test_analyst_strict_forces_analyst_and_disables_fast_path():
    merged = merge_systems(
        PROFILE_ADAPTIVE,
        {"analyst_strict": True, "analyst": False, "analyst_fast_path": True},
    )
    assert merged["analyst_strict"] is True
    assert merged["analyst"] is True
    assert merged["analyst_fast_path"] is False


def test_defer_analyst_off_only_when_strict():
    assert defer_analyst_for_systems({}) is True
    assert defer_analyst_for_systems({"analyst_strict": False}) is True
    assert defer_analyst_for_systems({"analyst_strict": True}) is False


def test_enable_strict_analyst_runtime_sets_validate_retry():
    ctx = {
        "systems": {"analyst_strict": True, "analyst": False, "analyst_fast_path": True},
        "token_economy": {"analyst_validate_retry": False},
    }
    enable_strict_analyst_runtime(ctx)
    assert ctx["systems"]["analyst"] is True
    assert ctx["systems"]["analyst_fast_path"] is False
    assert ctx["systems"]["memory"] is True
    assert ctx["token_economy"]["analyst_validate_retry"] is True
