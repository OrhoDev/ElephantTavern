"""Relationship backstory in prompts (co-presence + Lane R)."""

from engine.context import _build_scene_social_map
from engine.relationship_context import (
    condense_backstory,
    format_edge_with_backstory,
    resolve_relationship_backstory,
)
from engine.referenced_entities import build_referenced_entities_block
from unittest.mock import MagicMock

from engine.referenced_entities import ReferencedEntityIndex


def _ctx(characters, user_character="ren"):
    return {
        "user_character": user_character,
        "characters": characters,
        "scene": "Garage",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }


def test_social_map_includes_backstory_when_both_present():
    chars = [
        {
            "name": "Ren Carver",
            "relationship_triples": [
                {
                    "object": "Mira Ashford",
                    "predicate": "Ex-boyfriend/Stallmate (Aggressive annoyance)",
                    "context": "Mira left for Caldera Rim without telling her.",
                },
            ],
            "state": {
                "relationships": {
                    "Mira Ashford": "Ex-boyfriend/Stallmate (Aggressive annoyance)",
                },
            },
        },
        {
            "name": "Mira Ashford",
            "state": {"relationships": {}},
        },
    ]
    smap = _build_scene_social_map(_ctx(chars))
    assert "Mira left for Caldera Rim" in smap
    assert "Ren Carver" in smap


def test_social_map_omits_backstory_when_target_off_scene():
    chars = [
        {
            "name": "Ren Carver",
            "relationship_triples": [
                {
                    "object": "Mira Ashford",
                    "predicate": "Ex-boyfriend/Stallmate (Aggressive annoyance)",
                    "context": "Mira left for Caldera Rim without telling her.",
                },
            ],
            "state": {
                "relationships": {
                    "Mira Ashford": "Ex-boyfriend/Stallmate (Aggressive annoyance)",
                },
            },
        },
    ]
    smap = _build_scene_social_map(_ctx(chars))
    assert "Mira left for Caldera Rim" not in smap
    assert not str(smap or "").strip()


def test_resolve_backstory_prefers_triples():
    char = {
        "name": "Ren Carver",
        "relationship_triples": [
            {"object": "Mira Ashford", "predicate": "Ex", "context": "From triples."},
        ],
    }
    assert resolve_relationship_backstory(char, "Mira Ashford", use_db=False) == "From triples."


def test_condense_backstory_truncates():
    long = "word " * 80
    out = condense_backstory(long, max_len=40)
    assert len(out) <= 40
    assert out.endswith("…")


def test_lane_r_uses_backstory_for_off_scene_mention():
    state = MagicMock()
    state.characters = {
        "ren": {"name": "Ren Carver", "appearance": "Red hair."},
        "mira": {"name": "Mira Ashford", "appearance": "Ash-stained coat."},
    }
    state.techniques = {}
    state.items_catalog = {}
    state.world_rules = {}
    state.retriever = None
    state.referenced_entity_index = ReferencedEntityIndex.build(state)

    context = {
        "state_manager": state,
        "characters": [
            {
                "name": "Ren Carver",
                "character_id": "ren",
                "relationship_triples": [
                    {
                        "object": "Mira Ashford",
                        "predicate": "Ex (bitter)",
                        "context": "Mira abandoned their high-school relationship.",
                    },
                ],
                "state": {"relationships": {"Mira Ashford": "Ex (bitter)"}},
            },
        ],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(context, "Ren mutters about Mira Ashford again.")
    assert debug["selected_count"] >= 1
    assert "Mira abandoned" in block or "carries:" in block
