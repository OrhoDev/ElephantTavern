"""A1/A2: world-scoped entity identity, session-scoped vitals, coerce-at-write.

These tests fail against the pre-fix global-name entity table and unscoped vitals
supersession. They drive the real memory_store APIs and compare full vitals/location
state, not a single field.
"""

from __future__ import annotations

from engine.memory_store import (
    _connect,
    bulk_set_attributes,
    coerce_scoped_session_id,
    create_entity,
    ensure_memory_event_id,
    get_entity_id_by_name,
    normalize_memory_event_id,
    push_state_to_db,
    resolve_entity_attributes_bulk,
)


def _character(name: str, *, hp: int, energy: int, location: str, mood: str) -> dict:
    return {
        "name": name,
        "state": {
            "stats": {"hp": hp, "max_hp": 100, "energy": energy, "max_energy": 50},
            "status_effects": {},
            "conditions": [],
            "location": location,
        },
        "status": {"mood": mood},
    }


def _assert_vitals(attrs: dict, *, hp: int, energy: int):
    assert attrs.get("vitals.hp") == hp
    assert attrs.get("vitals.max_hp") == 100
    assert attrs.get("vitals.energy") == energy
    assert attrs.get("vitals.max_energy") == 50


def test_same_display_name_in_two_worlds_are_distinct_entities():
    """A1: equal names in different worlds must not share an entity row."""
    ashfall = create_entity("Jordan Reed", "character", world_id="ashfall_crossing")
    other = create_entity("Jordan Reed", "character", world_id="spet")

    assert ashfall != other
    assert get_entity_id_by_name("Jordan Reed", world_id="ashfall_crossing") == ashfall
    assert get_entity_id_by_name("Jordan Reed", world_id="spet") == other
    assert get_entity_id_by_name("jordan reed", world_id="ashfall_crossing") == ashfall


def test_create_entity_is_idempotent_within_a_world():
    first = create_entity("Mira Ashford", "character", world_id="ashfall_crossing")
    second = create_entity("mira ashford", "character", world_id="ashfall_crossing")
    assert first == second


def test_cross_world_vitals_do_not_supersede_each_other():
    """A1: HP written for one world's Jordan must not become the other world's HP."""
    ashfall = create_entity("Jordan Reed", "character", world_id="ashfall_crossing")
    other = create_entity("Jordan Reed", "character", world_id="spet")

    sid_a = ensure_memory_event_id({"memory_session_id": "ashfall-play-1"})
    sid_b = ensure_memory_event_id({"memory_session_id": "spet-play-1"})

    push_state_to_db(
        _character("Jordan Reed", hp=40, energy=12, location="Ember Market", mood="wary"),
        session_id=sid_a,
        turn_number=4,
        world_id="ashfall_crossing",
    )
    push_state_to_db(
        _character("Jordan Reed", hp=90, energy=40, location="Ashfall Crossing", mood="annoyed"),
        session_id=sid_b,
        turn_number=2,
        world_id="spet",
    )

    ash_attrs = resolve_entity_attributes_bulk([ashfall], session_event_id=sid_a, max_turn=4)[ashfall]
    spet_attrs = resolve_entity_attributes_bulk([other], session_event_id=sid_b, max_turn=2)[other]

    _assert_vitals(ash_attrs, hp=40, energy=12)
    _assert_vitals(spet_attrs, hp=90, energy=40)


def test_two_sessions_of_the_same_world_keep_independent_vitals():
    """A1: two playthroughs of one world must not share HP via a global vitals row."""
    eid = create_entity("Jordan Reed", "character", world_id="ashfall_crossing")
    sid_a = ensure_memory_event_id({"memory_session_id": "ashfall-save-a"})
    sid_b = ensure_memory_event_id({"memory_session_id": "ashfall-save-b"})

    push_state_to_db(
        _character("Jordan Reed", hp=25, energy=5, location="Cinder Chapel", mood="hurt"),
        session_id=sid_a,
        turn_number=8,
        world_id="ashfall_crossing",
    )
    push_state_to_db(
        _character("Jordan Reed", hp=100, energy=50, location="Crossing Gate", mood="calm"),
        session_id=sid_b,
        turn_number=1,
        world_id="ashfall_crossing",
    )

    attrs_a = resolve_entity_attributes_bulk([eid], session_event_id=sid_a, max_turn=8)[eid]
    attrs_b = resolve_entity_attributes_bulk([eid], session_event_id=sid_b, max_turn=1)[eid]

    _assert_vitals(attrs_a, hp=25, energy=5)
    _assert_vitals(attrs_b, hp=100, energy=50)


def test_bulk_set_attributes_never_persists_a_text_session_id():
    """A2: write primitives coerce session_id; a string must not land as TEXT."""
    eid = create_entity("Ren Carver", "character", world_id="ashfall_crossing")
    raw = "ashfall_crossing_FullQA_world_sim_1545_20260812_154545"
    expected = coerce_scoped_session_id(raw)
    assert expected == normalize_memory_event_id(raw)

    bulk_set_attributes(
        [
            {
                "entity_id": eid,
                "key": "vitals.hp",
                "value": 77,
                "value_type": "int",
                "source": "system",
                "session_id": raw,
                "turn_number": 5,
            },
            {
                "entity_id": eid,
                "key": "location.current",
                "value": "Ember Market",
                "value_type": "text",
                "source": "analyst",
                "session_id": raw,
                "turn_number": 5,
            },
        ]
    )

    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT key, session_id, typeof(session_id) AS t FROM attributes WHERE entity_id = ?",
            (eid,),
        ).fetchall()
    finally:
        conn.close()

    assert rows
    for row in rows:
        assert row["t"] == "integer", f"{row['key']} stored as {row['t']}"
        assert row["session_id"] == expected
