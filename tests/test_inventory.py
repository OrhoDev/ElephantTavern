from engine.inventory import (
    add_item,
    effective_inventory_for_character,
    ensure_state_inventory,
    format_carried_items_detail,
    format_inventory_for_prompt,
    humanize_item_slug,
    item_prompt_label,
    item_qty,
    merge_catalog_into_item,
    resolve_catalog_item_key,
    resolve_item_input,
)


def test_id_only_inventory_uses_humanized_prompt_label():
    line = format_inventory_for_prompt([{"id": "cracked-tally-sticks", "qty": 1}])
    assert "cracked-tally-sticks" not in line
    assert "Cracked Tally Sticks" in line


def test_item_prompt_label_prefers_catalog_name():
    catalog = {"ember-salt-vial": {"id": "ember-salt-vial", "name": "Ember-salt vial"}}
    assert item_prompt_label({"id": "ember-salt-vial", "qty": 1}, catalog) == "Ember-salt vial"


def test_humanize_item_slug():
    assert humanize_item_slug("practice-drum-pad") == "Practice Drum Pad"
    assert humanize_item_slug("peanut butter sandwich") == "Peanut Butter Sandwich"
    assert humanize_item_slug("session-peanut-butter-sandwich") == "Peanut Butter Sandwich"
    assert humanize_item_slug("USB Drive") == "USB Drive"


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


def test_merge_catalog_refreshes_image():
    inst = {"id": "ember-salt-vial", "qty": 2, "name": "Old"}
    lib = {
        "id": "ember-salt-vial",
        "name": "Ember-salt vial",
        "image": "/api/library/items/ember-salt-vial/icon",
    }
    out = merge_catalog_into_item(inst, lib)
    assert out["image"] == lib["image"]
    assert out["name"] == "Ember-salt vial"


def test_resolve_catalog_item_key_tolerates_slug_drift():
    catalog = {"ember-salt-vial": {"id": "ember-salt-vial", "name": "Ember-salt vial"}}
    assert resolve_catalog_item_key(catalog, "ember_salt_vial") == "ember-salt-vial"
    assert resolve_catalog_item_key(catalog, "Ember-salt vial") == "ember-salt-vial"
    assert resolve_catalog_item_key(catalog, "invented_blade") is None


def test_stackable_item_merges_into_one_stack():
    catalog = {"ember-salt-vial": {"id": "ember-salt-vial", "name": "Ember-salt vial", "stackable": True}}
    char = {"name": "Mira", "inventory": [], "state": {}}
    add_item(char, {"id": "ember-salt-vial", "qty": 1}, catalog=catalog)
    add_item(char, {"id": "ember-salt-vial", "qty": 2}, catalog=catalog)
    inv = char["state"]["inventory"]
    assert len(inv) == 1
    assert inv[0]["qty"] == 3
    assert item_qty(char, "ember_salt_vial") == 3


def test_non_stackable_item_stays_separate_instances():
    catalog = {"ash-blade": {"id": "ash-blade", "name": "Ash blade", "stackable": False}}
    char = {"name": "Mira", "inventory": [], "state": {}}
    add_item(char, {"id": "ash-blade", "qty": 1}, catalog=catalog)
    add_item(char, {"id": "ash-blade", "qty": 1}, catalog=catalog)
    inv = char["state"]["inventory"]
    assert len(inv) == 2
    assert item_qty(char, "ash-blade") == 2


def test_ensure_state_inventory_refreshes_image_from_catalog():
    char = {
        "inventory": [{"id": "ember-salt-vial", "qty": 1}],
        "state": {
            "inventory": [{"id": "ember-salt-vial", "qty": 1, "name": "Ember-salt vial"}],
        },
    }
    catalog = {
        "ember-salt-vial": {
            "id": "ember-salt-vial",
            "name": "Ember-salt vial",
            "image": "/api/library/items/ember-salt-vial/icon",
        }
    }
    ensure_state_inventory(char, catalog)
    assert char["state"]["inventory"][0]["image"] == catalog["ember-salt-vial"]["image"]


def test_an_emptied_pocket_is_not_refilled_from_the_card():
    chit = {"id": "guild-toll-chit", "name": "Guild toll chit", "description": "Stamped."}
    catalog = {"guild-toll-chit": chit}
    jordan = {"name": "Jordan", "inventory": [{"id": "guild-toll-chit"}], "state": {"inventory": []}}
    assert effective_inventory_for_character(jordan, catalog=catalog) == []
    assert format_carried_items_detail([jordan], catalog) == ""

    never_played = {"name": "Jordan", "inventory": [{"id": "guild-toll-chit"}], "state": {}}
    assert effective_inventory_for_character(never_played, catalog=catalog)
    assert format_carried_items_detail([never_played], catalog)
