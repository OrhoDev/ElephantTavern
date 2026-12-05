"""Relationship triple context (backstory) persistence."""

from engine.character_storage import sync_character_relationship_fields


def test_triples_preserve_context_field():
    char = {
        "name": "Ren Carver",
        "relationship_triples": [
            {
                "object": "Mira Ashford",
                "predicate": "Ex-boyfriend/Bandmate (Aggressive annoyance)",
                "context": "Mira left for Toronto without telling her.",
            },
        ],
        "state": {},
    }
    out = sync_character_relationship_fields(char)
    assert out["relationship_triples"][0]["context"] == "Mira left for Toronto without telling her."
    assert out["state"]["relationships"]["Mira Ashford"] == "Ex-boyfriend/Bandmate (Aggressive annoyance)"
