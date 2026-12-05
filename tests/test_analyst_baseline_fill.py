"""Python fills attribute old_value from Known Schema after extract parse."""

from engine.analyst import parse_analyst_extraction
from engine.analyst.attributes import fill_attribute_baselines


def test_fill_attribute_baselines_from_db_state():
    changes = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "status.mood",
            "new_value": "irritated",
            "confidence": 0.9,
        }
    ]
    db = {"Ren Carver": {"status.mood": "guarded"}}
    fill_attribute_baselines(changes, db)
    assert changes[0]["old_value"] == "guarded"
    assert changes[0]["_db_old_value"] == "guarded"


def test_parse_analyst_extraction_fills_when_db_state_passed():
    raw = """{
      "changes": [{
        "type": "attribute",
        "entity": "Kesh",
        "attribute": "inventory.sword",
        "new_value": true,
        "confidence": 0.9
      }]
    }"""
    db = {"Kesh": {"inventory.sword": False}}
    parsed = parse_analyst_extraction(raw, db_state=db)
    assert len(parsed) == 1
    assert parsed[0]["old_value"] is False
    assert parsed[0]["_db_old_value"] is False


def test_model_old_value_not_overwritten_when_present():
    changes = [
        {
            "type": "attribute",
            "entity": "A",
            "attribute": "status.mood",
            "old_value": "custom",
            "new_value": "calm",
            "confidence": 0.8,
        }
    ]
    fill_attribute_baselines(changes, {"A": {"status.mood": "guarded"}})
    assert changes[0]["old_value"] == "custom"
    assert changes[0]["_db_old_value"] == "guarded"
