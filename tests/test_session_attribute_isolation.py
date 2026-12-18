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


def test_seed_places_offcast_from_authored_location(tmp_path, monkeypatch):
    """Off-cast roster members keep authored places so off-screen systems can see them."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    ctx = {
        "memory_session_id": "session_offcast",
        "turn_count": 0,
        "scene": "Crossing Gate",
        "memory_isolated": False,
        "world": "test",
        "characters": [{"name": "Jordan Reed"}, {"name": "Guild Officer Kesh"}],
        "state_manager": type(
            "SM",
            (),
            {
                "world_name": "test",
                "characters": {
                    "jordan_reed": {"name": "Jordan Reed"},
                    "guild_officer_kesh": {
                        "name": "Guild Officer Kesh",
                        "location": "Crossing Gate",
                    },
                    "mira_ashford": {
                        "name": "Mira Ashford",
                        "location": "Ember Market",
                    },
                    "ren_carver": {
                        "name": "Ren Carver",
                        "work_location": "Ember Market",
                    },
                },
            },
        )(),
    }
    sid = ensure_memory_event_id(ctx)
    seed_session_roster_locations(ctx)

    from engine.memory_store import get_entity_ids_by_names, resolve_entity_attributes_bulk

    ids = get_entity_ids_by_names(
        ["Jordan Reed", "Guild Officer Kesh", "Mira Ashford", "Ren Carver"],
        world_id="test",
    )
    attrs = resolve_entity_attributes_bulk(list(ids.values()), session_event_id=sid, max_turn=0)
    assert attrs[ids["Jordan Reed"]].get("location.current") == "Crossing Gate"
    assert attrs[ids["Guild Officer Kesh"]].get("location.current") == "Crossing Gate"
    assert attrs[ids["Mira Ashford"]].get("location.current") == "Ember Market"
    assert attrs[ids["Ren Carver"]].get("location.current") == "Ember Market"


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


def test_revert_tombstones_the_live_session_row_not_bootstrap_or_another_save(tmp_path, monkeypatch):
    """Two active rows that differ only by session_id: revert the one being played."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    from engine.memory_store import _connect, delete_attribute, delete_relation

    subject = create_entity("Ren Carver", "character", world_id="revert-world")
    obj = create_entity("Jordan Reed", "character", world_id="revert-world")
    conn = _connect()
    try:
        def _attr(session_id, value):
            cur = conn.execute(
                """
                INSERT INTO attributes (
                    entity_id, key, value, value_type, confidence, source,
                    session_id, turn_number, created_at
                ) VALUES (?, 'status.mood', ?, 'text', 1.0, 'analyst', ?, 3, 1)
                """,
                (subject, value, session_id),
            )
            return int(cur.lastrowid)

        def _rel(session_id, strength):
            cur = conn.execute(
                """
                INSERT INTO relations (
                    subject_id, predicate, object_id, strength, valence, source,
                    session_id, created_at, source_turn
                ) VALUES (?, 'trusts', ?, ?, 'neutral', 'analyst', ?, 1, 3)
                """,
                (subject, obj, strength, session_id),
            )
            return int(cur.lastrowid)

        boot = _attr(None, "bootstrap")
        live = _attr(11, "live")
        other = _attr(22, "other")
        rel_boot = _rel(None, 0.1)
        rel_live = _rel(11, 0.8)
        rel_other = _rel(22, 0.3)
        conn.commit()
    finally:
        conn.close()

    assert delete_attribute(subject, "status.mood", session_id=11, world_id="other-world") is False
    assert delete_attribute(subject, "status.mood", session_id=11, world_id="revert-world") is True
    assert delete_relation(subject, "trusts", obj, session_id=11, world_id="revert-world") is True

    conn = _connect()
    try:
        def _superseded(table, row_id):
            return conn.execute(
                f"SELECT superseded_by FROM {table} WHERE id = ?",
                (row_id,),
            ).fetchone()["superseded_by"]

        assert _superseded("attributes", boot) is None
        assert _superseded("attributes", other) is None
        assert _superseded("attributes", live) is not None
        assert conn.execute("SELECT value FROM attributes WHERE id = ?", (other,)).fetchone()["value"] == "other"
        assert conn.execute("SELECT value FROM attributes WHERE id = ?", (boot,)).fetchone()["value"] == "bootstrap"
        assert _superseded("relations", rel_boot) is None
        assert _superseded("relations", rel_other) is None
        assert _superseded("relations", rel_live) is not None
        assert conn.execute(
            """
            SELECT COUNT(*) AS n FROM attributes
            WHERE entity_id = ? AND key = 'status.mood' AND session_id = 11
              AND superseded_by IS NULL
            """,
            (subject,),
        ).fetchone()["n"] == 0
        assert conn.execute(
            """
            SELECT COUNT(*) AS n FROM relations
            WHERE subject_id = ? AND predicate = 'trusts' AND session_id = 11
              AND superseded_by IS NULL
            """,
            (subject,),
        ).fetchone()["n"] == 0
    finally:
        conn.close()


def test_other_playthrough_relation_memo_is_not_world_backstory(tmp_path, monkeypatch):
    """A save's relation memo is not the authored backstory of every other save."""
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    from engine.memory_store import get_relationship_memo_text, set_relation, upsert_relationship_memo
    from engine.relationship_context import resolve_relationship_backstory

    subject = create_entity("Ren Carver", "character", world_id="camp")
    obj = create_entity("Mira Ashford", "character", world_id="camp")
    set_relation(
        subject,
        "knows",
        obj,
        memo="Session A private: the spare key is under the mat.",
        source="analyst",
        session_id=11,
    )

    assert get_relationship_memo_text("Ren Carver", "Mira Ashford", world_id="camp") is None
    assert (
        resolve_relationship_backstory(
            {"name": "Ren Carver"},
            "Mira Ashford",
            world_id="camp",
        )
        == ""
    )

    upsert_relationship_memo(
        "Ren Carver",
        "Mira Ashford",
        "Authored: they met at the crossing.",
        session_id=11,
        world_id="camp",
    )
    text = get_relationship_memo_text("Ren Carver", "Mira Ashford", world_id="camp")
    assert text == "Authored: they met at the crossing."
    assert "spare key" not in text
    assert (
        resolve_relationship_backstory(
            {"name": "Ren Carver"},
            "Mira Ashford",
            world_id="camp",
        )
        == "Authored: they met at the crossing."
    )
    assert get_relationship_memo_text("Ren Carver", "Mira Ashford", world_id="other-world") is None


def test_memory_event_id_stable_for_uuid():
    ctx = {"memory_session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890"}
    a = ensure_memory_event_id(ctx)
    b = ensure_memory_event_id(ctx)
    assert a == b
    assert a > 0
    assert ctx["memory_event_id"] == a


def test_resolve_memory_event_id_from_digit_string():
    from engine.memory_store import resolve_memory_event_id

    ctx = {"memory_session_id": "42"}
    assert resolve_memory_event_id(ctx) == 42


def test_set_attribute_no_duplicate_active_rows():
    from engine.memory_store import _connect, get_active_attributes

    eid = create_entity("Dup Attr Test", "character", world_id="test")
    set_attribute(eid, "status.mood", "calm", "str")
    set_attribute(eid, "status.mood", "hostile", "str")
    attrs = get_active_attributes(eid)
    assert attrs["status.mood"] == "hostile"
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
            (eid, "status.mood"),
        ).fetchone()
        assert int(row["n"]) == 1
    finally:
        conn.close()
