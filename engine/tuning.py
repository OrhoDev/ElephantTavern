"""Numbers and switches the player can turn, in plain words.

A knob belongs to a tuning set, like an edited prompt does (``engine.prompt_overrides``).
Code asks for ``knob("goals.hours")`` when it needs the value, never at import time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Union

Value = Union[int, float, bool]


@dataclass(frozen=True)
class Knob:
    id: str
    group: str
    label: str
    help: str
    default: Value
    low: float = 0
    high: float = 1
    step: float = 1


KNOBS = (
    Knob("notes.on", "Memory", "Write memory notes", "After each turn, a small request writes down what happened. Off: cheaper, but old scenes are found by their wording only.", True),
    Knob("facts.on", "Memory", "Sort out lasting facts", "Now and then, a request marks notes that stay true about a person, such as family or a promise.", True),
    Knob("picks.on", "Memory", "Pick facts before a reply", "A quick request before each reply chooses the old facts that matter for your message. Off: a little faster.", True),
    Knob("picks.most", "Memory", "Facts it may pick", "More finds more, and fills the prompt sooner.", 6, 1, 15),
    Knob("facts.room", "Memory", "Room for facts", "The share of memory space for facts about people. The rest is for scenes.", 0.35, 0.1, 0.8, 0.05),
    Knob("people.on", "People", "Remember people the story makes up", "Reads new names after a turn and keeps their looks, manner and wishes.", True),
    Knob("people.shown", "People", "Invented people in the prompt", "How many of them the narrator is reminded of at once.", 5, 1, 12),
    Knob("telling.on", "People", "Work out who tells a secret", "A quick request before a reply, only in a scene where somebody holds a secret.", True),
    Knob("goals.on", "World", "Goals move while time passes", "People and factions get on with their goals out of your sight.", True),
    Knob("goals.hours", "World", "Story hours before anybody moves", "Less makes a busier world.", 8, 1, 72),
    Knob("goals.most", "World", "Most moves after a time skip", "Even after months, no more than this many goals move at once.", 4, 1, 10),
    Knob("goals.luck", "World", "How often a move works out", "The rest are setbacks.", 0.6, 0, 1, 0.05),
    Knob("goals.news", "World", "Turns that news stays fresh", "How long the narrator is reminded of what others did.", 4, 1, 15),
    Knob("goals.wild", "World", "How inventive the moves are", "The temperature for goals over time. Higher is stranger.", 0.8, 0, 1.5, 0.05),
    Knob("storylines.on", "Storylines", "Storylines", "Trouble in the world that builds up with or without you.", True),
    Knob("storylines.days", "Storylines", "Story days between moves", "Less makes trouble grow faster. A storyline can have its own number in Studio.", 2, 1, 60),
    Knob("storylines.luck", "Storylines", "How often it gets worse", "Otherwise it holds still or eases.", 0.55, 0, 1, 0.05),
    Knob("storylines.alone", "Storylines", "They can end without you", "Off: a storyline waits at the breaking point until you are there or end it.", True),
    Knob("storylines.grow", "Storylines", "New ones begin by themselves", "From rival groups, secrets and broken promises in this world.", True),
    Knob("storylines.most", "Storylines", "Storylines at once", "No new one begins while this many are running.", 2, 1, 6),
    Knob("storylines.gap", "Storylines", "Story days before a new one", "Counted from the last one that began or ended.", 4, 1, 90),
    Knob("storylines.wild", "Storylines", "How inventive they are", "The temperature for storylines. Higher is stranger.", 0.8, 0, 1.5, 0.05),
    Knob("rolls.easy", "Dice", "Easy: roll at least", "On a die with 20 sides. Lower means it works more often.", 5, 2, 20),
    Knob("rolls.medium", "Dice", "Medium: roll at least", "11 works half the time.", 10, 2, 20),
    Knob("rolls.hard", "Dice", "Hard: roll at least", "15 works about one time in three.", 15, 2, 20),
    Knob("rolls.desperate", "Dice", "Desperate: roll at least", "19 works one time in ten.", 19, 2, 20),
    Knob("rolls.extremes", "Dice", "A 1 and a 20 are special", "A 1 always goes badly wrong, and a 20 goes better than hoped.", True),
    Knob("suggest.count", "Writing help", "Lines to choose from", "How many suggested lines you get.", 3, 2, 5),
    Knob("suggest.wild", "Writing help", "How varied suggested lines are", "The temperature for suggestions.", 0.95, 0, 1.5, 0.05),
    Knob("ask.wild", "Writing help", "Ask the narrator: freedom", "Low sticks to what was said. High guesses more.", 0.4, 0, 1.5, 0.05),
    Knob("ask.long", "Writing help", "Ask the narrator: longest answer", "In tokens. 100 tokens are about 75 words.", 800, 200, 3000, 100),
)
_BY_ID = {row.id: row for row in KNOBS}


def clean(knob_id: str, value: Any) -> Value:
    """The value inside its limits. ValueError for an unknown knob or something that is no number."""
    row = _BY_ID.get(str(knob_id or ""))
    if row is None:
        raise ValueError("Unknown setting")
    if isinstance(row.default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{row.label} is on or off")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ValueError(f"{row.label} needs a number")
    number = min(row.high, max(row.low, value))
    return int(round(number)) if isinstance(row.default, int) else round(float(number), 3)


def knob(knob_id: str) -> Any:
    from engine.prompt_overrides import active_set

    return active_set()["knobs"].get(knob_id, _BY_ID[knob_id].default)


def public_knobs(stored: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "id": row.id, "group": row.group, "label": row.label, "help": row.help, "default": row.default,
            "low": row.low, "high": row.high, "step": row.step, "switch": isinstance(row.default, bool),
            "value": stored.get(row.id, row.default), "customized": row.id in stored,
        }
        for row in KNOBS
    ]
