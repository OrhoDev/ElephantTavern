"""World bootstrap seeds technique grants onto the memory graph."""

import json

from engine.memory_store import bootstrap_world_to_db, get_active_attributes, get_entity_id_by_name


def test_bootstrap_seeds_technique_grants():
    bootstrap_world_to_db(
        "ash_test",
        {"setting": "Ash town."},
        {
            "ren": {
                "name": "Ren Kade",
                "type": "character",
                "appearance": "Ash coat.",
                "base_techniques": ["ember-lance"],
                "inventory": [{"id": "ember-salt-vial", "qty": 1}],
                "state": {"unlocked_techniques": ["ash-veil"], "stats": {"hp": 100}},
            }
        },
    )
    eid = get_entity_id_by_name("Ren Kade", world_id="ash_test")
    assert eid
    attrs = get_active_attributes(eid)
    assert json.loads(attrs["techniques.base"]) == ["ember-lance"]
    assert json.loads(attrs["techniques.unlocked"]) == ["ash-veil"]
    assert "inventory.json" in attrs
