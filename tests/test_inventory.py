from engine.inventory import merge_catalog_into_item, resolve_item_input


def test_merge_catalog_copies_description():
    inst = {"id": "ember-salt-vial", "qty": 2}
    lib = {
        "id": "ember-salt-vial",
        "name": "Ember-salt vial",
        "description": "Glass vial of ember-salt; fuel for ash-rites.",
        "prompt_blurb": "ember-salt vial",
        "effects": "Powers one ash-rite technique",
    }
    out = merge_catalog_into_item(inst, lib)
    assert out["description"] == lib["description"]
    assert out["effects"] == lib["effects"]


def test_resolve_item_uses_catalog_description():
    catalog = {
        "ember-salt-vial": {
            "id": "ember-salt-vial",
            "name": "Ember-salt vial",
            "description": "Glass vial of ember-salt; fuel for ash-rites.",
            "prompt_blurb": "ember-salt vial",
            "effects": "Powers one ash-rite technique",
        }
    }
    out = resolve_item_input({"id": "ember-salt-vial", "qty": 2}, catalog)
    assert out["name"] == "Ember-salt vial"
    assert out["description"] == "Glass vial of ember-salt; fuel for ash-rites."
