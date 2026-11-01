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
            for name in (names or ["Kim", "Ramona"])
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
    untouched = expand_query_with_aliases("Here, take this.", ctx)
    assert untouched == "Here, take this."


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
    log_event(sid, 1, "turn", "It is silver.", witnesses=["Kim", "Ramona"])
    log_event(sid, 4, "turn", "It is gold.", witnesses=["Kim"])
    block = render_story_objects_block(
        ctx,
        "",
        scene_names=["Kim", "Ramona"],
        current_turn=4,
    )
    assert "silver" in block
    assert "gold" not in block


def test_inventory_add_writes_holds_and_the_pocket(fresh_db):
    ctx = _ctx("save-pocket", names=["Kim"])
    change = {
        "type": "attribute",
        "entity": "Kim",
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


def test_unknown_item_does_not_mint_a_card(fresh_db):
    ctx = _ctx("save-bare")
    change = {
        "entity": "Kim",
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
            "entity": "Kim",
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
    purge_session_memory_after_turn(sid, 1)
    load_checkpoint_into_context(snap, ctx)
    block = render_story_objects_block(ctx, "the gift", current_turn=1)
    assert "silver" in block
    assert "gold" not in block
    assert ctx.get("session_items")
    pocket = ctx["characters"][0]["state"].get("inventory") or []
    assert pocket
