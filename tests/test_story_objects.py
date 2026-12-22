"""Story-object cards on the entity ledger. No live model."""

from types import SimpleNamespace

from engine.ese.apply import apply_ese_ops
from engine.ese.attributes import _apply_inventory_attribute
from engine.memory.events import log_event
from engine.memory.identity import resolve_memory_event_id
from engine.memory.replay import (
    load_checkpoint_into_context,
    materialize_checkpoint_state,
    purge_session_memory_after_turn,
)
from engine.story_objects import (
    ensure_item_card,
    expand_query_with_aliases,
    load_cards,
    render_story_objects_block,
    resolve_story_object_target,
    set_card_fact,
)


def _ctx(session_key: str, *, names=None):
    return {
        "memory_session_id": session_key,
        "world_name": "card-world",
        "turn_count": 4,
        "state_manager": SimpleNamespace(
            world_name="card-world",
            items_catalog={
                "necklace": {"id": "necklace", "name": "Sister gift"},
            },
        ),
        "characters": [
            {"name": name, "state": {"inventory": []}}
            for name in (names or ["Ren", "Sera"])
        ],
    }


def _sid(ctx) -> int:
    return int(resolve_memory_event_id(ctx))


def test_card_keeps_the_previous_material(fresh_db):
    ctx = _ctx("save-a")
    eid = ensure_item_card(ctx, slug="necklace", label="Sister gift", catalog_id="necklace")
    assert set_card_fact(ctx, eid, "material", "silver", turn_number=1)
    assert set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    from engine.memory.schema import _connect

    conn = _connect()
    rows = conn.execute(
        "SELECT value, superseded_by FROM attributes WHERE entity_id = ? AND key = 'material' ORDER BY id",
        (eid,),
    ).fetchall()
    conn.close()
    assert [r["value"] for r in rows] == ["silver", "gold"]
    assert rows[0]["superseded_by"] is not None
    assert rows[1]["superseded_by"] is None


def test_material_change_rewrites_the_label(fresh_db):
    ctx = _ctx("save-label")
    eid = ensure_item_card(ctx, slug="silver-necklace", label="silver necklace")
    set_card_fact(ctx, eid, "material", "silver", turn_number=1)
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    card = load_cards(ctx)[0]
    assert card["label"].lower() == "gold necklace"
    assert "silver necklace" in [alias.lower() for alias in card["aliases"]]
    block = render_story_objects_block(ctx, "gold necklace", current_turn=4)
    assert "gold necklace" in block
    assert "silver before that" in block
    purge_session_memory_after_turn(_sid(ctx), 1)
    restored = load_cards(ctx)[0]
    assert restored["label"].lower() == "silver necklace"
    block = render_story_objects_block(ctx, "silver necklace", current_turn=1)
    assert "silver necklace" in block
    assert "gold" not in block


def test_private_material_keeps_the_public_label(fresh_db):
    ctx = _ctx("save-private-label")
    sid = _sid(ctx)
    eid = ensure_item_card(ctx, slug="silver-necklace", label="silver necklace")
    set_card_fact(ctx, eid, "material", "silver", turn_number=1)
    log_event(sid, 1, "turn", "It is silver.", witnesses=["Ren", "Sera"])
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    log_event(sid, 4, "turn", "It is gold.", witnesses=["Ren"])
    block = render_story_objects_block(
        ctx,
        "necklace",
        scene_names=["Ren", "Sera"],
        current_turn=4,
    )
    assert "silver necklace" in block
    assert "gold necklace" not in block
    assert "gold" not in block


def test_rewind_restores_silver(fresh_db):
    ctx = _ctx("save-rewind")
    eid = ensure_item_card(ctx, slug="necklace", label="Sister gift", catalog_id="necklace")
    set_card_fact(ctx, eid, "material", "silver", turn_number=1)
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    purge_session_memory_after_turn(_sid(ctx), 1)
    block = render_story_objects_block(ctx, "Sister gift", current_turn=1)
    assert "silver" in block
    assert "gold" not in block


def test_alias_expands_recall_tokens(fresh_db):
    ctx = _ctx("save-alias")
    eid = ensure_item_card(ctx, slug="necklace", label="Sister gift", catalog_id="necklace")
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    set_card_fact(ctx, eid, "alias.gift", "the gift", turn_number=4)
    expanded = expand_query_with_aliases("Here, take this, the gift.", ctx)
    assert "Sister gift" in expanded
    assert "gold" in expanded
    assert "necklace" in expanded
    spoken = expand_query_with_aliases("Here, take this, it's a gift.", ctx)
    assert "Sister gift" in spoken
    assert "necklace" in spoken
    assert "gold" in spoken
    untouched = expand_query_with_aliases("Here, take this.", ctx)
    assert untouched == "Here, take this."
    block = render_story_objects_block(ctx, "Here, take this, it's a gift.", current_turn=4)
    assert "Sister gift" in block
    assert "gold" in block


def test_short_name_reuses_the_longer_card(fresh_db):
    ctx = _ctx("save-short")
    eid = ensure_item_card(ctx, slug="silver-necklace", label="silver necklace")
    set_card_fact(ctx, eid, "material", "silver", turn_number=1)
    found, flag = resolve_story_object_target("necklace", ctx)
    assert found == eid
    assert flag == ""
    reused = ensure_item_card(ctx, slug="necklace", label="necklace")
    assert reused == eid
    assert len(load_cards(ctx)) == 1
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    cards = load_cards(ctx)
    assert cards[0]["label"].lower() == "gold necklace"
    assert "silver necklace" in [alias.lower() for alias in cards[0]["aliases"]]
    found, flag = resolve_story_object_target("silver necklace", ctx)
    assert found == eid
    assert flag == ""
    expanded = expand_query_with_aliases("Turns out the necklace is gold.", ctx)
    assert "gold necklace" in expanded
    assert "silver necklace" in expanded
    assert "gold" in expanded
    block = render_story_objects_block(ctx, "the necklace", current_turn=4)
    assert "gold necklace" in block
    assert "gold" in block
    reused_gold, gold_flag = resolve_story_object_target("gold necklace", ctx)
    assert reused_gold == eid
    assert gold_flag == ""
    other = ensure_item_card(ctx, slug="gold-ring", label="gold ring")
    assert other != eid
    ambiguous, amb_flag = resolve_story_object_target("necklace", ctx)
    assert ambiguous == eid
    assert amb_flag == ""


def test_second_save_does_not_see_the_necklace(fresh_db):
    first = _ctx("save-one")
    second = _ctx("save-two")
    ensure_item_card(first, slug="necklace", label="Sister gift", catalog_id="necklace")
    set_card_fact(
        first,
        ensure_item_card(first, slug="necklace", label="Sister gift", catalog_id="necklace"),
        "alias.gift",
        "the gift",
        turn_number=1,
    )
    assert load_cards(second) == []
    eid, flag = resolve_story_object_target("Sister gift", second)
    assert eid is None
    assert flag == "entity_not_in_session"
    own, own_flag = resolve_story_object_target("the gift", first)
    assert own and own_flag == ""


def test_missed_correction_stays_off_the_block(fresh_db):
    ctx = _ctx("save-witness")
    sid = _sid(ctx)
    eid = ensure_item_card(ctx, slug="necklace", label="Sister gift", catalog_id="necklace")
    set_card_fact(ctx, eid, "material", "silver", turn_number=1)
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)
    log_event(sid, 1, "turn", "It is silver.", witnesses=["Ren", "Sera"])
    log_event(sid, 4, "turn", "It is gold.", witnesses=["Ren"])
    block = render_story_objects_block(
        ctx,
        "",
        scene_names=["Ren", "Sera"],
        current_turn=4,
    )
    assert "silver" in block
    assert "gold" not in block


def test_offscene_inventory_is_on_the_sheet_they_return_with(fresh_db):
    import copy

    from engine.presence.carried import CARRIED_SHEETS_KEY, apply_carried_sheet, remember_departure

    card = {
        "name": "Mira",
        "character_id": "mira",
        "state": {"inventory": [], "stats": {"hp": 10, "max_hp": 100}},
    }

    class _Cards:
        world_name = "card-world"
        items_catalog = {"necklace": {"id": "necklace", "name": "Sister gift"}}
        characters = {"mira": card}

        def get_character(self, key):
            token = str(key or "").strip().lower()
            for row in self.characters.values():
                if token in {
                    str(row.get("name") or "").lower(),
                    str(row.get("character_id") or "").lower(),
                }:
                    return row
            return None

    ctx = _ctx("save-away", names=[])
    ctx["state_manager"] = _Cards()
    ctx["characters"] = []
    wounded = copy.deepcopy(card)
    wounded["state"]["inventory"] = [{"id": "old", "name": "Old", "qty": 1}]
    wounded["state"]["stats"]["hp"] = 10
    ctx["turn_count"] = 1
    remember_departure(ctx, wounded)
    ctx["turn_count"] = 4

    assert _apply_inventory_attribute(
        {"entity": "Mira", "attribute": "inventory.necklace", "new_value": 1},
        "inventory.necklace",
        ctx,
        [],
        turn_number=4,
    )
    assert ctx["characters"] == []
    stored = next(iter(ctx[CARRIED_SHEETS_KEY].values()))
    assert stored["left_turn"] == 1
    ids = [row.get("id") for row in stored["pocket"]]
    assert "necklace" in ids
    assert "old" in ids

    arriving = copy.deepcopy(card)
    assert apply_carried_sheet(ctx, arriving)
    arrived = [row.get("id") for row in arriving["state"]["inventory"]]
    assert "necklace" in arrived
    assert "old" in arrived
    assert arriving["state"]["stats"]["hp"] != 10


def test_inventory_add_writes_holds_and_the_pocket(fresh_db):
    ctx = _ctx("save-pocket", names=["Ren"])
    change = {
        "type": "attribute",
        "entity": "Ren",
        "attribute": "inventory.necklace",
        "new_value": 1,
    }
    assert _apply_inventory_attribute(change, "inventory.necklace", ctx, [], turn_number=2)
    pocket = ctx["characters"][0]["state"]["inventory"]
    assert any(str(row.get("id")) == "necklace" for row in pocket)
    from engine.memory.schema import _connect

    conn = _connect()
    row = conn.execute(
        """
        SELECT r.strength
        FROM relations r
        JOIN entities o ON o.id = r.object_id
        WHERE r.predicate = 'holds' AND r.superseded_by IS NULL
          AND o.name LIKE 's%:%'
        """
    ).fetchone()
    conn.close()
    assert row is not None
    assert float(row["strength"]) == 1.0


def test_a_new_holder_replaces_the_old_one_and_a_drop_clears_the_edge(fresh_db):
    ctx = _ctx("save-transfer", names=["Jordan", "Ren"])
    assert _apply_inventory_attribute(
        {"entity": "Jordan", "attribute": "inventory.necklace", "new_value": 1},
        "inventory.necklace",
        ctx,
        [],
        turn_number=1,
    )
    assert _apply_inventory_attribute(
        {"entity": "Ren", "attribute": "inventory.necklace", "new_value": 1},
        "inventory.necklace",
        ctx,
        [],
        turn_number=2,
    )
    from engine.memory.attributes import get_active_relations, set_relation
    from engine.story_objects import _holder_entity

    def _holders() -> list[str]:
        return [
            str(row.get("subject") or "")
            for row in get_active_relations(ctx["memory_session_id"], ctx)
            if str(row.get("predicate") or "") == "holds"
        ]

    assert _holders() == ["Ren"]
    set_relation(
        _holder_entity(ctx, {"name": "Jordan"}),
        "promised",
        _holder_entity(ctx, {"name": "Ren"}),
        strength=0.0,
        valence="neutral",
        memo="open promise: rent",
        source="social_stage",
        session_id=_sid(ctx),
    )
    assert _apply_inventory_attribute(
        {"entity": "Ren", "attribute": "inventory.necklace", "new_value": 0},
        "inventory.necklace",
        ctx,
        [],
        turn_number=3,
    )
    rels = get_active_relations(ctx["memory_session_id"], ctx)
    assert _holders() == []
    assert any(
        str(row.get("predicate") or "") == "promised" and float(row.get("strength") or 0) == 0.0
        for row in rels
    )


def test_loss_of_a_stored_attribute_does_not_need_a_catalog_id(fresh_db):
    ctx = _ctx("save-drop-attr", names=["Kaelen"])
    from engine.ese.apply import apply_ese_ops
    from engine.memory.attributes import get_active_attributes, set_attribute
    from engine.memory.identity import create_entity, world_id_from_context

    eid = create_entity("Kaelen", "character", world_id=world_id_from_context(ctx))
    set_attribute(eid, "inventory.golden_artifact", True, "bool", source="architect")
    change = {
        "type": "attribute",
        "entity": "Kaelen",
        "attribute": "inventory.golden_artifact",
        "new_value": False,
        "committed": True,
        "confidence": 1.0,
        "_entity_id": eid,
    }
    apply_ese_ops(
        [change],
        ctx,
        session_id=_sid(ctx),
        turn_number=2,
        persist_changes=True,
    )
    assert change.get("flag") != "item_not_in_catalog"
    assert get_active_attributes(eid).get("inventory.golden_artifact") is False
    missing = {
        "type": "attribute",
        "entity": "Kaelen",
        "attribute": "inventory.not_a_real_thing",
        "new_value": False,
        "committed": True,
        "_entity_id": eid,
    }
    apply_ese_ops(
        [missing],
        ctx,
        session_id=_sid(ctx),
        turn_number=3,
        persist_changes=True,
    )
    assert missing.get("flag") == "item_not_in_catalog"
    assert "inventory.not_a_real_thing" not in get_active_attributes(eid)


def test_other_session_inventory_row_is_not_already_owned(fresh_db):
    """Two active inventory rows, same entity and key, different saves.

    The ESE check for session B does not treat session A's row as already owned.
    """
    from engine.ese.attributes import _existing_inventory_attribute
    from engine.memory.attributes import get_active_attributes, set_attribute
    from engine.memory.identity import create_entity, world_id_from_context

    ctx_a = _ctx("inv-own-a", names=["Kaelen"])
    ctx_c = _ctx("inv-own-c", names=["Kaelen"])
    ctx_b = _ctx("inv-own-b", names=["Kaelen"])
    eid = create_entity("Kaelen", "character", world_id=world_id_from_context(ctx_a))
    set_attribute(
        eid,
        "inventory.lantern",
        True,
        "bool",
        source="analyst",
        session_id=_sid(ctx_a),
    )
    set_attribute(
        eid,
        "inventory.lantern",
        True,
        "bool",
        source="analyst",
        session_id=_sid(ctx_c),
    )
    assert get_active_attributes(eid).get("inventory.lantern") is True
    assert get_active_attributes(eid, session_id=_sid(ctx_b)).get("inventory.lantern") is None
    assert get_active_attributes(eid, session_id=_sid(ctx_a)).get("inventory.lantern") is True

    change = {
        "entity": "Kaelen",
        "attribute": "inventory.lantern",
        "new_value": False,
        "_entity_id": eid,
    }
    assert _existing_inventory_attribute(change, ctx_b, "inventory.lantern") is False
    assert _existing_inventory_attribute(change, ctx_a, "inventory.lantern") is True


def test_unknown_item_does_not_mint_a_card(fresh_db):
    ctx = _ctx("save-bare")
    change = {
        "entity": "Ren",
        "attribute": "inventory.this",
        "new_value": 1,
    }
    assert _apply_inventory_attribute(change, "inventory.this", ctx, []) is False
    assert load_cards(ctx) == []


def test_analyst_fact_rejects_unknown_key_and_other_session(fresh_db):
    ctx = _ctx("save-apply")
    eid = ensure_item_card(ctx, slug="necklace", label="Sister gift", catalog_id="necklace")
    sid = _sid(ctx)
    applied = apply_ese_ops(
        [{
            "type": "attribute",
            "attribute": "material",
            "new_value": "gold",
            "_entity_id": eid,
            "confidence": 0.9,
            "committed": True,
        }],
        ctx,
        session_id=sid,
        turn_number=4,
        persist_changes=True,
    )
    assert applied["attribute_count"] == 1
    other = _ctx("save-other")
    missing, flag = resolve_story_object_target(f"s{sid}:necklace", other)
    assert missing is None
    assert flag == "other_session"
    rejected = apply_ese_ops(
        [{
            "type": "attribute",
            "attribute": "color",
            "new_value": "blue",
            "_entity_id": eid,
            "committed": True,
        }],
        ctx,
        session_id=sid,
        turn_number=5,
        persist_changes=True,
    )
    assert rejected["attribute_count"] == 0


def test_apply_joins_gift_and_rewind_restores_silver(fresh_db):
    ctx = _ctx("save-chain")
    ctx["systems"] = {"inventory": True, "inventory_emergent": True}
    ctx["state_manager"].items_catalog = {}
    sid = _sid(ctx)
    apply_ese_ops(
        [{
            "type": "attribute",
            "entity": "Ren",
            "attribute": "inventory.sister_gift",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
        }],
        ctx,
        session_id=sid,
        turn_number=1,
        persist_changes=True,
    )
    cards = load_cards(ctx)
    assert len(cards) == 1
    label = cards[0]["label"]
    apply_ese_ops(
        [
            {
                "type": "attribute",
                "entity": label,
                "attribute": "material",
                "new_value": "silver",
                "committed": True,
                "confidence": 0.9,
            },
            {
                "type": "attribute",
                "entity": label,
                "attribute": "alias.gift",
                "new_value": "the gift",
                "committed": True,
                "confidence": 0.9,
            },
        ],
        ctx,
        session_id=sid,
        turn_number=1,
        persist_changes=True,
    )
    snap = materialize_checkpoint_state(ctx)
    apply_ese_ops(
        [{
            "type": "attribute",
            "entity": label,
            "attribute": "material",
            "new_value": "gold",
            "committed": True,
            "confidence": 0.9,
        }],
        ctx,
        session_id=sid,
        turn_number=4,
        persist_changes=True,
    )
    expanded = expand_query_with_aliases("Here, take this, the gift.", ctx)
    assert label in expanded
    assert "gold" in expanded
    assert "the gift" in expanded
    purge_session_memory_after_turn(sid, 1)
    load_checkpoint_into_context(snap, ctx)
    block = render_story_objects_block(ctx, "the gift", current_turn=1)
    assert "silver" in block
    assert "gold" not in block
    assert ctx.get("session_items")
    pocket = ctx["characters"][0]["state"].get("inventory") or []
    assert pocket
