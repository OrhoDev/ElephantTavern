"""Relationship triples ↔ state.relationships sync."""

from engine.character_storage import sync_character_relationship_fields


def test_triples_compile_to_state_map():
    char = {
        "name": "Test",
        "relationship_triples": [
            {"object": "Alice", "predicate": "Rival"},
            {"object": "Bob", "predicate": "Ally"},
        ],
        "state": {},
    }
    out = sync_character_relationship_fields(char)
    assert out["state"]["relationships"] == {"Alice": "Rival", "Bob": "Ally"}


def test_state_map_compiles_to_triples():
    char = {
        "name": "Test",
        "state": {"relationships": {"Alice": "Friend"}},
    }
    out = sync_character_relationship_fields(char)
    assert out["relationship_triples"] == [{"object": "Alice", "predicate": "Friend"}]


def test_triples_win_when_both_present():
    char = {
        "relationship_triples": [{"object": "Alice", "predicate": "From triples"}],
        "state": {"relationships": {"Alice": "Stale"}},
    }
    out = sync_character_relationship_fields(char)
    assert out["state"]["relationships"]["Alice"] == "From triples"
