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


def _ctx(characters, user_character="kim"):
    return {
        "user_character": user_character,
        "characters": characters,
        "scene": "Garage",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }


def test_social_map_includes_backstory_when_both_present():
    chars = [
        {
            "name": "Kim Pine",
            "relationship_triples": [
                {
                    "object": "Scott Pilgrim",
                    "predicate": "Ex-boyfriend/Bandmate (Aggressive annoyance)",
                    "context": "Scott left for Toronto without telling her.",
                },
            ],
            "state": {
                "relationships": {
                    "Scott Pilgrim": "Ex-boyfriend/Bandmate (Aggressive annoyance)",
                },
            },
        },
        {
            "name": "Scott Pilgrim",
            "state": {"relationships": {}},
        },
    ]
    smap = _build_scene_social_map(_ctx(chars))
    assert "Scott left for Toronto" in smap
    assert "Kim Pine" in smap


def test_social_map_omits_backstory_when_target_off_scene():
    chars = [
        {
            "name": "Kim Pine",
            "relationship_triples": [
                {
                    "object": "Scott Pilgrim",
                    "predicate": "Ex-boyfriend/Bandmate (Aggressive annoyance)",
                    "context": "Scott left for Toronto without telling her.",
                },
            ],
            "state": {
                "relationships": {
                    "Scott Pilgrim": "Ex-boyfriend/Bandmate (Aggressive annoyance)",
                },
            },
        },
    ]
    smap = _build_scene_social_map(_ctx(chars))
    assert "Scott left for Toronto" not in smap
    assert "No established relationships" in smap or "infer hostility" in smap


def test_resolve_backstory_prefers_triples():
    char = {
        "name": "Kim Pine",
        "relationship_triples": [
            {"object": "Scott Pilgrim", "predicate": "Ex", "context": "From triples."},
        ],
    }
    assert resolve_relationship_backstory(char, "Scott Pilgrim", use_db=False) == "From triples."


def test_condense_backstory_truncates():
    long = "word " * 80
    out = condense_backstory(long, max_len=40)
    assert len(out) <= 40
    assert out.endswith("…")


def test_lane_r_uses_backstory_for_off_scene_mention():
    state = MagicMock()
    state.characters = {
        "kim": {"name": "Kim Pine", "appearance": "Red hair."},
        "scott": {"name": "Scott Pilgrim", "appearance": "Bass player."},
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
                "name": "Kim Pine",
                "character_id": "kim",
                "relationship_triples": [
                    {
                        "object": "Scott Pilgrim",
                        "predicate": "Ex (bitter)",
                        "context": "Scott abandoned their high-school relationship.",
                    },
                ],
                "state": {"relationships": {"Scott Pilgrim": "Ex (bitter)"}},
            },
        ],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(context, "Kim mutters about Scott Pilgrim again.")
    assert debug["selected_count"] >= 1
    assert "Scott abandoned" in block or "carries:" in block
