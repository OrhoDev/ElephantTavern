"""Session-scoped character attributes do not leak across play sessions."""

from __future__ import annotations

from api.init_runtime import sanitize_characters_for_client
from engine.memory_store import (
    bulk_set_attributes,
    create_entity,
    ensure_memory_event_id,
    ensure_schema,
    get_session_attributes_bulk,
    resolve_entity_attributes_bulk,
    set_attribute,
)
from engine.context.session_persist import seed_session_roster_locations


def _ctx(session_id: str, scene: str, *, turn: int = 0) -> dict:
    return {
        "memory_session_id": session_id,
        "turn_count": turn,
        "scene": scene,
        "memory_isolated": False,
        "world": "test",
        "characters": [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
    }


def test_new_session_does_not_inherit_old_location(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    kim = create_entity("Ren Carver", "character", world_id="test")
    create_entity("Jordan Reed", "character", world_id="test")

    old_ctx = _ctx("session_old", "parking lot")
    old_sid = ensure_memory_event_id(old_ctx)
    bulk_set_attributes(
        [
            {
                "entity_id": kim,
                "key": "location.current",
                "value": "parking lot",
                "value_type": "text",
                "source": "analyst",
                "session_id": old_sid,
                "turn_number": 3,
            }
        ]
    )

    new_ctx = _ctx("session_new", "Jordan and Ren's apartment")
    new_sid = ensure_memory_event_id(new_ctx)
    seed_session_roster_locations(new_ctx)

    new_attrs = resolve_entity_attributes_bulk([kim], session_event_id=new_sid, max_turn=0)
    assert new_attrs[kim].get("location.current") == "Jordan and Ren's apartment"

    old_attrs = get_session_attributes_bulk([kim], old_sid, 3)
    assert old_attrs[kim].get("location.current") == "parking lot"

    out = sanitize_characters_for_client(
        new_ctx["characters"],
        "scott",
        play_context=new_ctx,
    )
    kim_row = next(r for r in out if r["name"] == "Ren Carver")
    assert kim_row.get("current_location") == "Jordan and Ren's apartment"
    kim_live = next(c for c in new_ctx["characters"] if c["name"] == "Ren Carver")
    assert (kim_live.get("location") or {}).get("current") == "Jordan and Ren's apartment"


def test_scene_commit_does_not_drag_someone_who_already_has_a_place(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    from engine.location.travel import commit_scene_move

    ctx = _ctx("session_stay", "Apartment")
    ctx["characters"][0]["location"] = {"current": "Kitchen"}
    ensure_memory_event_id(ctx)
    seed_session_roster_locations(ctx)
    kim = next(c for c in ctx["characters"] if c["name"] == "Ren Carver")
    assert kim["location"]["current"] == "Kitchen"
    commit_scene_move(ctx, "The Park")
    assert kim["location"]["current"] == "Kitchen"
    jack = next(c for c in ctx["characters"] if c["name"] == "Jordan Reed")
    assert jack["location"]["current"] == "Apartment"


def test_seed_creates_entities_for_new_roster_members(tmp_path, monkeypatch):
    """Starting cast without prior memory rows still get the session scene."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    create_entity("Ren Carver", "character", world_id="test")
    new_ctx = {
        "memory_session_id": "session_cast",
        "turn_count": 0,
        "scene": "Toronto house party",
        "memory_isolated": False,
        "world": "test",
        "characters": [
            {"name": "Ren Carver"},
            {"name": "Young Courier"},
            {"name": "Sera Voss"},
        ],
    }
    new_sid = ensure_memory_event_id(new_ctx)
    assert seed_session_roster_locations(new_ctx) == 3

    out = sanitize_characters_for_client(
        new_ctx["characters"],
        "scott",
        play_context=new_ctx,
    )
    by_name = {r["name"]: r.get("current_location") for r in out}
    assert by_name["Ren Carver"] == "Toronto house party"
    assert by_name["Young Courier"] == "Toronto house party"
    assert by_name["Sera Voss"] == "Toronto house party"

    from engine.memory_store import get_entity_ids_by_names, resolve_entity_attributes_bulk

    ids = get_entity_ids_by_names(
        ["Ren Carver", "Young Courier", "Sera Voss"],
        world_id="test",
    )
    assert len(ids) == 3
    attrs = resolve_entity_attributes_bulk(list(ids.values()), session_event_id=new_sid, max_turn=0)
    for eid in ids.values():
        assert attrs[eid].get("location.current") == "Toronto house party"


def test_knowledge_and_inventory_are_session_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    kim = create_entity("Ren Carver", "character", world_id="test")
    old_ctx = _ctx("know_old", "parking lot")
    old_sid = ensure_memory_event_id(old_ctx)
    bulk_set_attributes(
        [
            {
                "entity_id": kim,
                "key": "knowledge.julie_secret",
                "value": "Lane hates coffee",
                "value_type": "text",
                "source": "analyst",
                "session_id": old_sid,
                "turn_number": 2,
            },
            {
                "entity_id": kim,
                "key": "inventory.drums",
                "value": "true",
                "value_type": "bool",
                "source": "analyst",
                "session_id": old_sid,
                "turn_number": 2,
            },
            {
                "entity_id": kim,
                "key": "status.mood",
                "value": "irritable",
                "value_type": "text",
                "source": "analyst",
                "session_id": old_sid,
                "turn_number": 2,
            },
        ]
    )

    new_ctx = _ctx("know_new", "Apartment")
    new_sid = ensure_memory_event_id(new_ctx)
    seed_session_roster_locations(new_ctx)

    new_attrs = resolve_entity_attributes_bulk([kim], session_event_id=new_sid, max_turn=0)
    assert "knowledge.julie_secret" not in new_attrs.get(kim, {})
    assert "inventory.drums" not in new_attrs.get(kim, {})
    assert "status.mood" not in new_attrs.get(kim, {})
    assert new_attrs[kim].get("location.current") == "Apartment"

    old_attrs = resolve_entity_attributes_bulk([kim], session_event_id=old_sid, max_turn=2)
    assert old_attrs[kim].get("knowledge.julie_secret") == "Lane hates coffee"
    assert old_attrs[kim].get("inventory.drums") is True
    assert old_attrs[kim].get("status.mood") == "irritable"


def test_architect_baseline_survives_into_a_fresh_session(tmp_path, monkeypatch):
    """World starting state is authored truth; only untagged dynamic writes are purged."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    kim = create_entity("Ren Carver", "character", world_id="test")
    set_attribute(kim, "inventory.drumsticks", 2, "int", source="architect")
    set_attribute(kim, "status.mood", "wary", "text", source="architect")
    # An analyst write that never got tagged with a session must not become a
    # world default visible to every playthrough.
    set_attribute(kim, "knowledge.julie_secret", "Lane hates coffee", "text", source="analyst")

    ctx = _ctx("fresh_session", "Apartment")
    sid = ensure_memory_event_id(ctx)
    attrs = resolve_entity_attributes_bulk([kim], session_event_id=sid, max_turn=0)

    assert attrs[kim].get("inventory.drumsticks") == 2
    assert attrs[kim].get("status.mood") == "wary"
    assert "knowledge.julie_secret" not in attrs[kim]


def test_relations_are_session_scoped(tmp_path, monkeypatch):
    from engine.memory_store import bulk_set_relations, get_active_relations

    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    kim = create_entity("Ren Carver", "character", world_id="test")
    julie = create_entity("Lane Ash", "character", world_id="test")
    old_ctx = _ctx("rel_old", "parking lot")
    old_sid = ensure_memory_event_id(old_ctx)
    bulk_set_relations(
        [
            {
                "subject_id": kim,
                "predicate": "distrusts",
                "object_id": julie,
                "strength": 0.8,
                "valence": "negative",
                "session_id": old_sid,
            }
        ]
    )

    new_ctx = _ctx("rel_new", "Apartment")
    new_sid = ensure_memory_event_id(new_ctx)
    assert get_active_relations(new_ctx["memory_session_id"], new_ctx) == []
    old_rels = get_active_relations(old_ctx["memory_session_id"], old_ctx)
    assert len(old_rels) == 1
    assert old_rels[0]["predicate"] == "distrusts"


def test_sanitize_without_session_context_ignores_other_session_dynamic_attrs(tmp_path, monkeypatch):
    """Legacy global analyst rows without session_id still surface when no play_context."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    eid = create_entity("Ren Carver", "character", world_id="ashfall_crossing")
    set_attribute(eid, "location.current", "Living Room", "text", source="analyst")

    out = sanitize_characters_for_client(
        [{"name": "Ren Carver", "state": {}}],
        "ashfall_crossing",
        memory_isolated=False,
    )
    assert out[0].get("current_location") == "Living Room"
