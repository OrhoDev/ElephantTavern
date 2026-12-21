"""Analyst attribute allowlist, caps, and prompt filtering."""

from engine.analyst import (
    _physical_validator_bypass,
    _skip_validator_llm,
    calculate_relation_valence,
    get_confidence_tier,
    is_valid_attribute_key,
    parse_analyst_extraction,
)
from engine.analyst.attributes import (
    cap_extractions,
    filter_attributes_for_prompt,
    is_allowed_analyst_attribute,
    is_location_value_sane,
)


def test_rejects_micro_status_keys():
    raw = """{
      "changes": [
        {"type": "attribute", "entity": "Kesh", "attribute": "status.jaw_position", "new_value": "tense", "confidence": 1.0},
        {"type": "attribute", "entity": "Kesh", "attribute": "status.eye_movement", "new_value": "tracking", "confidence": 1.0},
        {"type": "attribute", "entity": "Kesh", "attribute": "status.mood", "new_value": "hostile", "confidence": 0.9},
        {"type": "attribute", "entity": "Kesh", "attribute": "location.current", "new_value": "Hall", "confidence": 0.9}
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["attribute"] == "location.current"


def test_rejects_absurd_location():
    raw = """{
      "changes": [
        {"type": "attribute", "entity": "Kesh", "attribute": "location.current", "new_value": "same location as Cyrus", "confidence": 1.0},
        {"type": "attribute", "entity": "Kesh", "attribute": "location.current", "new_value": "Training hall", "confidence": 0.9}
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["new_value"] == "Training hall"


def test_allows_technique_level_key():
    assert is_allowed_analyst_attribute("technique.smoke-step.level")
    raw = """{
      "changes": [
        {"type": "attribute", "entity": "Kesh", "attribute": "technique.smoke-step.level", "new_value": 3, "confidence": 0.95}
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1


def test_snap_inventory_key_collapses_invented_variants():
    from engine.analyst.attributes import snap_inventory_key

    existing = ["inventory.gold", "status.mood"]
    assert snap_inventory_key("inventory.gold_coins", existing) == "inventory.gold"
    assert snap_inventory_key("inventory.gold", existing) == "inventory.gold"
    # A different object that only shares the gold_ prefix stays distinct.
    assert snap_inventory_key("inventory.gold_medallion", existing) == "inventory.gold_medallion"
    # Unrelated items are left alone.
    assert snap_inventory_key("inventory.iron_key", existing) == "inventory.iron_key"
    # Non-inventory keys are never touched.
    assert snap_inventory_key("status.mood", existing) == "status.mood"


def test_inventory_precondition_flags_false_premise_and_negatives():
    from engine.analyst.attributes import inventory_precondition_conflict

    # Model asserts a count that contradicts the record.
    assert inventory_precondition_conflict("inventory.gold", 1000, 15, 0)
    # A counted resource asserted as a plain boolean.
    assert inventory_precondition_conflict("inventory.gold", True, 15, False)
    # Counts may not go negative.
    assert inventory_precondition_conflict("inventory.gold", 15, 15, -985)
    assert inventory_precondition_conflict("inventory.gold", 15, 15, 5) is None
    assert inventory_precondition_conflict("inventory.gold", "none", 15, 5) is None
    assert inventory_precondition_conflict("inventory.iron_key", True, None, False) is None
    assert inventory_precondition_conflict("status.mood", "calm", "angry", "sad") is None


def test_cap_extractions_limits_attributes():
    changes = [
        {"type": "attribute", "entity": "A", "attribute": "status.mood", "new_value": "a", "confidence": 0.5},
        {"type": "attribute", "entity": "B", "attribute": "status.mood", "new_value": "b", "confidence": 0.9},
        {"type": "attribute", "entity": "C", "attribute": "status.mood", "new_value": "c", "confidence": 0.8},
        {"type": "attribute", "entity": "D", "attribute": "status.mood", "new_value": "d", "confidence": 0.7},
        {"type": "attribute", "entity": "E", "attribute": "status.mood", "new_value": "e", "confidence": 0.6},
        {"type": "relation", "subject": "A", "predicate": "trusts", "object": "B", "confidence": 0.9},
    ]
    capped = cap_extractions(changes)
    attrs = [c for c in capped if c["type"] == "attribute"]
    rels = [c for c in capped if c["type"] == "relation"]
    assert len(attrs) == 4
    assert attrs[0]["entity"] == "B"
    assert len(rels) == 1


def test_physical_bypass_for_location_and_inventory():
    loc = {"type": "attribute", "attribute": "location.current", "confidence": 0.5}
    inv = {"type": "attribute", "attribute": "inventory.sword", "confidence": 0.5}
    assert _physical_validator_bypass(loc) is True
    assert _physical_validator_bypass(inv) is True
    assert _skip_validator_llm(loc, None) is True
    assert _skip_validator_llm(inv, None) is True


def test_mood_uses_physical_bypass_under_thin_analyst():
    ext = {"type": "attribute", "attribute": "status.mood", "confidence": 0.95}
    assert _skip_validator_llm(ext, None) is True


def test_filter_attributes_for_prompt_drops_micro_status():
    attrs = {
        "status.mood": "hostile",
        "status.jaw_position": "tense",
        "vitals.hp": 80,
        "technique.smoke-step.level": 2,
    }
    filtered = filter_attributes_for_prompt(attrs)
    assert "status.mood" not in filtered
    assert "vitals.hp" in filtered
    assert "technique.smoke-step.level" in filtered
    assert "status.jaw_position" not in filtered


def test_is_location_value_sane():
    assert is_location_value_sane("Training hall") is True
    assert is_location_value_sane("same location as Cyrus") is False


def test_is_valid_attribute_key():
    assert is_valid_attribute_key("vitals.health") is True
    assert is_valid_attribute_key("inventory.has_sword") is True
    assert is_valid_attribute_key("status.is_poisoned") is True

    assert is_valid_attribute_key("health") is False  # Missing category
    assert is_valid_attribute_key("vitals.health.max") is False  # Too many parts (per our regex)
    assert is_valid_attribute_key("vitals-health") is False
    assert is_valid_attribute_key("") is False


def test_inventory_and_vitals_aliases_survive_parse():
    pickup = parse_analyst_extraction(
        '{"changes":[{"type":"inventory","id":"ancient_iron_key","value":true}]}',
        known_entities=["Kaelen"],
    )
    assert len(pickup) == 1
    assert pickup[0]["type"] == "attribute"
    assert pickup[0]["entity"] == "Kaelen"
    assert pickup[0]["attribute"] == "inventory.ancient_iron_key"
    assert pickup[0]["new_value"] is True

    damage = parse_analyst_extraction(
        '{"changes":[{"type":"vitals_delta","target":"Kaelen","vitals":{"hp":-25}}]}',
        known_entities=["Kaelen"],
        context={
            "_analyst_message": "The blade catches Kaelen across the ribs. He takes 25 damage.",
        },
    )
    assert len(damage) == 1
    assert damage[0]["type"] == "vitals_delta"
    assert damage[0]["entity"] == "Kaelen"


def test_get_confidence_tier():
    assert get_confidence_tier(0.95) == "auto_commit"
    assert get_confidence_tier(0.85) == "auto_commit"
    assert get_confidence_tier(0.84) == "flag"
    assert get_confidence_tier(0.60) == "flag"
    assert get_confidence_tier(0.59) == "reject"
    assert get_confidence_tier(0.10) == "reject"


def test_calculate_relation_valence():
    assert calculate_relation_valence(0.8) == "friendly"
    assert calculate_relation_valence(0.6) == "friendly"
    assert calculate_relation_valence(0.1) == "neutral"
    assert calculate_relation_valence(-0.1) == "neutral"
    assert calculate_relation_valence(-0.6) == "hostile"
    assert calculate_relation_valence(-0.9) == "hostile"
