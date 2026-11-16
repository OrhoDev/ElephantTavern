"""Deterministic evaluation matrix for the v2 public intent contract.

This deliberately evaluates the parser/prompt contract, not a provider's prose
quality.  Live provider evaluation belongs in an opt-in test because it spends
the user's API budget and must record the configured model route.
"""

from __future__ import annotations

import pytest

from engine.context import build_decision_prompt, create_context, format_npc_decisions_for_narrator
from engine.intent_plan import (
    acting_npc_specs,
    intent_schema_v2,
    parse_intent_output_v2,
)
from engine.state_manager import StateManager


def _context(npc_count: int, *, duplicate_names: bool = False, defeated: bool = False):
    player = {
        "name": "Player",
        "character_id": "player",
        "is_player": True,
        "state": {"stats": {"hp": 100}, "relationships": {}},
    }
    npcs = []
    for index in range(npc_count):
        name = "Guard" if duplicate_names else f"Guard {index + 1}"
        npcs.append(
            {
                "name": name,
                "character_id": f"guard_{index + 1}",
                "goals": ["hold the gate"],
                "personality": "Disciplined and alert.",
                "secrets": [
                    {
                        "id": f"guard-{index + 1}-secret",
                        "body": f"private code word brass-{index + 1}",
                        "audiences": [f"guard_{index + 1}"],
                    }
                ],
                "state": {
                    "stats": {"hp": 0 if defeated and index == 0 else 100},
                    "conditions": ["Incapacitated"] if defeated and index == 0 else [],
                    "relationships": {},
                },
            }
        )
    return create_context(
        state_manager=StateManager(world_name="standalone", enable_retriever=False),
        characters=[player, *npcs],
        user_character="player",
        scene="Gate",
        mode="api",
    )


@pytest.mark.parametrize("npc_count", [1, 2, 4, 8])
def test_intent_v2_contract_across_roster_sizes(npc_count):
    context = _context(npc_count)
    actors = acting_npc_specs(context)
    prompt = build_decision_prompt(context, "I advance on the gate.")
    schema = intent_schema_v2(actors)

    assert [row["actor_id"] for row in actors] == [
        f"guard_{i}" for i in range(1, npc_count + 1)
    ]
    assert schema["properties"]["actions"]["items"]["properties"]["actor_id"]["enum"] == [
        row["actor_id"] for row in actors
    ]
    assert "<acting_npcs>" in prompt
    if npc_count <= 1:
        assert "private code word" in prompt
    else:
        assert "private code word" not in prompt
    assert "Witnessed memory" not in prompt

    raw = {
        "environment": "The gate chain rattles.",
        "actions": [
            {
                "actor_id": actor["actor_id"],
                "action": "holds the line",
                "beat": "disciplined pressure",
                "target_id": "player",
            }
            for actor in actors
        ],
    }
    plan, kind, issues = parse_intent_output_v2(raw, actors=actors)
    assert kind == "contract"
    assert not issues
    assert len(plan["actions"]) == npc_count
    assert format_npc_decisions_for_narrator(plan).count("DO holds the line") == npc_count


def test_intent_v2_excludes_defeated_actor_but_keeps_them_visible():
    context = _context(2, defeated=True)
    actors = acting_npc_specs(context)
    prompt = build_decision_prompt(context, "I press forward.")

    assert [row["actor_id"] for row in actors] == ["guard_2"]
    assert "Guard 1" in prompt
    assert "DEFEATED / incapacitated" in prompt
    assert "guard_1 = Guard 1" not in prompt
    assert "guard_2 = Guard 2" in prompt


def test_intent_v2_preserves_duplicate_display_names_by_actor_id():
    context = _context(2, duplicate_names=True)
    actors = acting_npc_specs(context)
    raw = {
        "environment": "",
        "actions": [
            {
                "actor_id": "guard_1",
                "action": "takes the left side",
                "beat": "formation",
                "target_id": None,
            },
            {
                "actor_id": "guard_2",
                "action": "takes the right side",
                "beat": "formation",
                "target_id": None,
            },
        ],
    }
    plan, kind, issues = parse_intent_output_v2(raw, actors=actors)

    assert kind == "contract"
    assert not issues
    assert [row["actor_id"] for row in plan["actions"]] == ["guard_1", "guard_2"]
    assert [row["action"] for row in plan["actions"]] == [
        "takes the left side",
        "takes the right side",
    ]


def test_intent_v2_rejects_non_contract_json_without_silent_line_parse():
    actors = acting_npc_specs(_context(2))
    plan, kind, issues = parse_intent_output_v2(
        "Guard 1: DO holds the line | BEAT duty | AT player",
        actors=actors,
    )
    assert plan is None
    assert kind == "failed"
    assert "invalid_json" in issues
