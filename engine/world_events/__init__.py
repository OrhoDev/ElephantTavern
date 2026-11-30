"""Off-screen beats authorized by relation, place, stat, and status blocks.

The model may write the sentence. It may not invent the condition.
A card's prose cannot authorize a beat. A numbered relationship on the
card can, when the save has no row for that pair.
"""

from engine.world_events.blocks import CONDITION_BLOCKS, find_event_seeds
from engine.world_events.recall import add_event_witness, witnessed_section
from engine.world_events.run import run_offscreen_events

__all__ = [
    "CONDITION_BLOCKS",
    "add_event_witness",
    "find_event_seeds",
    "run_offscreen_events",
    "witnessed_section",
]
