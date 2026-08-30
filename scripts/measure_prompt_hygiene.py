"""One-shot baseline measurement for prompt hygiene (run before/after cuts)."""
from __future__ import annotations

from engine.analyst import run_extractor
from engine.context import build_decision_prompt, build_prompt, create_context
from engine.message_format import format_analyst_turn_message
from engine.state_manager import StateManager


def main() -> None:
    sm = StateManager(world_name="standalone", enable_retriever=False)
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "appearance": "Travel cloak, mud-caked boots.",
        "psychology_and_rp": "Practical, dry humor under stress.",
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
        "psychology_and_rp": "Careful scout; measures words; protective of ash-lung patients.",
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
        "psychology_and_rp": "Restless merchant; hears every rumor twice.",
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
    for label, combat in (("social", False), ("combat", True)):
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
        user = (
            "I tell Mira to flank while I hold the runner."
            if combat
            else "I ask Mira about the toll argument."
        )
        intent = build_decision_prompt(ctx, user)
        narrator = build_prompt(ctx, user)
        captured: dict = {}

        def ask(prompt, system, temperature=0.2, max_tokens=512):
            captured["prompt"] = prompt
            return '{"changes": []}', 0, 0, None

        msg = format_analyst_turn_message(
            "Jordan Reed",
            "I hand Mira the key.",
            "Mira takes the iron key without smiling.",
        )
        run_extractor(
            msg,
            '{"Mira Ashford": {"status.mood": "guarded"}}',
            ask,
            roster=["Jordan Reed", "Mira Ashford"],
            witnesses=["Jordan Reed", "Mira Ashford"],
            extraction_mode="social" if not combat else "combat",
        )
        print(
            f"{label}: intent={len(intent)} narrator={len(narrator)} "
            f"analyst={len(captured['prompt'])}"
        )


if __name__ == "__main__":
    main()
