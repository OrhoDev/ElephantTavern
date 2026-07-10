"""Relationship triple context (backstory) persistence."""

from engine.character_storage import sync_character_relationship_fields


def test_triples_preserve_context_field():
    char = {
        "name": "Kim Pine",
        "relationship_triples": [
            {
                "object": "Scott Pilgrim",
                "predicate": "Ex-boyfriend/Bandmate (Aggressive annoyance)",
                "context": "Scott left for Toronto without telling her.",
            },
        ],
        "state": {},
    }
    out = sync_character_relationship_fields(char)
    assert out["relationship_triples"][0]["context"] == "Scott left for Toronto without telling her."
    assert out["state"]["relationships"]["Scott Pilgrim"] == "Ex-boyfriend/Bandmate (Aggressive annoyance)"
