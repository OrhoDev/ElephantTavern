"""Turn rail is a projection of what Python already decided."""

from engine.pipeline import build_turn_rail, patch_turn_rail_analyst


def test_turn_rail_order_and_occupancy_arrival():
    rail = build_turn_rail(
        {
            "encounter": {"applied": True, "reason": "occupancy", "names": ["Kim Pine"]},
            "referee_skip": {"skipped": True, "reason": "dpr_social_mode"},
            "intent_skip": {"skipped": True, "reason": "dpr_social_mode"},
            "llm_stages": {"narrator": True, "analyst": True},
            "analyst_pipeline": {"deferred": True, "reason": "queued_background"},
        }
    )
    ids = [chip["id"] for chip in rail]
    assert ids == ["occupancy", "referee", "intent", "narration", "analyst"]
    by_id = {chip["id"]: chip for chip in rail}
    assert by_id["occupancy"]["ran"] is True
    assert by_id["occupancy"]["reason"] == "arrived"
    assert by_id["occupancy"]["detail"] == "Kim Pine"
    assert by_id["referee"]["reason"] == "social"
    assert by_id["intent"]["ran"] is False
    assert by_id["narration"]["ran"] is True
    assert by_id["analyst"]["reason"] == "deferred"


def test_turn_rail_occupancy_same_site_and_combat():
    same = build_turn_rail({"encounter": {"applied": False, "reason": "same_site", "site": "crossing_gate"}})
    assert same[0]["reason"] == "same_site"
    combat = build_turn_rail({"encounter": {"applied": False, "reason": "combat_active"}})
    assert combat[0]["reason"] == "combat"
    off = build_turn_rail({"encounter": {"applied": False, "reason": "systems_encounters_off"}})
    assert off[0]["reason"] == "off"
    empty = build_turn_rail({"encounter": {"applied": False, "reason": "no_authored_occupants", "location": "Burger joint"}})
    assert empty[0]["reason"] == "empty"
    assert empty[0]["detail"] == "Burger joint"


def test_turn_rail_referee_blocked_and_narration_failed():
    rail = build_turn_rail(
        {
            "referee_skip": {"skipped": True, "reason": "code_referee_block"},
            "code_referee": {"reason": "blocked"},
            "narration_failed": {"reason": "empty_narration"},
            "analyst_skip": {"skipped": True, "reason": "systems_analyst_off"},
            "analyst_pipeline": {"skipped": True},
        }
    )
    by_id = {chip["id"]: chip for chip in rail}
    assert by_id["referee"]["reason"] == "blocked"
    assert by_id["narration"]["ran"] is False
    assert by_id["narration"]["reason"] == "failed"
    assert by_id["analyst"]["reason"] == "skipped"


def test_turn_rail_inline_world_analyst():
    rail = build_turn_rail(
        {
            "llm_stages": {"referee": True, "intent": True, "narrator": True, "analyst": True},
            "referee_skip": {"skipped": False, "reason": "hard_rule_triggered"},
            "intent_skip": {"skipped": False, "reason": "2_active_npcs"},
            "analyst_pipeline": {"status": "success", "persist_changes": True, "extractions": []},
        }
    )
    by_id = {chip["id"]: chip for chip in rail}
    assert by_id["referee"]["ran"] is True
    assert by_id["intent"]["ran"] is True
    assert by_id["analyst"]["reason"] == "world"


def test_patch_turn_rail_analyst_flips_deferred_to_world():
    diag = {
        "turn_rail": build_turn_rail(
            {"analyst_pipeline": {"deferred": True, "reason": "queued_background"}}
        )
    }
    assert diag["turn_rail"][-1]["reason"] == "deferred"
    patch_turn_rail_analyst(diag, "world")
    assert diag["turn_rail"][-1]["reason"] == "world"
    assert diag["turn_rail"][-1]["ran"] is True
