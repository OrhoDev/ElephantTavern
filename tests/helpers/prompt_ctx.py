"""Ashfall-ish play context for prompt size / hygiene tests."""

from __future__ import annotations

from engine.context import create_context
from engine.state_manager import StateManager


def ashfallish_ctx(*, combat: bool = False):
    sm = StateManager(world_name="standalone", enable_retriever=False)
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "appearance": "Travel cloak, mud-caked boots.",
        "personality": "Practical, dry humor under stress.",
        "goals": ["survive the crossing"],
        "speech_style": "Short, concrete sentences.",
        "example_dialogue": [
            {"speaker": "Jordan Reed", "text": "Toll first. Questions later."},
        ],
        "base_techniques": ["caldera-sprint"],
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100},
            "relationships": {},
            "inventory": [{"id": "guild-toll-chit", "name": "Guild Toll Chit", "qty": 1}],
            "unlocked_techniques": [],
        },
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "appearance": "Scout leathers, ash-filter mask at her belt.",
        "personality": "Careful scout; measures words; protective of ash-lung patients.",
        "goals": ["keep the Chapel quiet", "avoid Guild notice"],
        "enemies": [],
        "combat_behavior": "Opens distance; uses Caldera Sprint to break contact.",
        "speech_style": "Low voice, clipped; rarely jokes.",
        "example_dialogue": [
            {"speaker": "Mira Ashford", "text": "Don't say that name at the gate."},
            {"speaker": "Mira Ashford", "text": "Mask on. Fog thickens north."},
        ],
        "base_techniques": ["ember-lance", "ash-veil", "caldera-sprint"],
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 90, "max_energy": 100},
            "relationships": {},
            "inventory": [{"id": "ash-filter-mask", "name": "Ash-filter Mask", "qty": 1}],
            "unlocked_techniques": [],
        },
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren_carver",
        "appearance": "Market apron, brass scale.",
        "personality": "Restless merchant; hears every rumor twice.",
        "goals": ["keep the stall open"],
        "enemies": [],
        "combat_behavior": "Runs or bargains; does not fight.",
        "speech_style": "Fast talk; market cadence.",
        "example_dialogue": [
            {"speaker": "Ren Carver", "text": "Ash fog hides pickpockets after five meters."},
        ],
        "base_techniques": [],
        "state": {
            "stats": {"hp": 80, "max_hp": 80, "energy": 50, "max_energy": 50},
            "relationships": {},
            "inventory": [],
            "unlocked_techniques": [],
        },
    }
    chars = [player, mira] if not combat else [player, mira, ren]
    ctx = create_context(
        state_manager=sm,
        characters=chars,
        user_character="jordan_reed",
        scene="Crossing Gate",
        mode="api",
        starting_scenario="Ash drifts over the crossing. Toll argument at the gate.",
    )
    ctx["characters"] = chars
    ctx["_dpr_mode"] = "combat" if combat else "social"
    ctx["systems"] = {
        "lore": True,
        "techniques": True,
        "inventory": True,
        "analyst": True,
        "memory": True,
        "npc_intent": True,
    }
    ctx["history"] = [
        {"role": "user", "content": "I nod to Mira at the gate."},
        {"role": "assistant", "content": "Mira adjusts her mask and watches the queue."},
        {"role": "user", "content": "Any word from the Guild scribes?"},
        {
            "role": "assistant",
            "content": 'Ren leans on the booth. "They want names for every cough."',
        },
    ]
    return ctx


_ashfallish_ctx = ashfallish_ctx
