"""What the player can do to a storyline: start, push, calm, pause, go on, end.

``push``, ``calm`` and ``end`` without words set where it goes. The sentence about it is
written before the next reply, like any other move.
"""

from __future__ import annotations

from typing import Any, Dict, List

from engine.storylines import record
from engine.storylines.authored import STAGES, authored_storylines, clean, normalize_storyline
from engine.storylines.moves import _planned, switched_on
from engine.storylines.telling import list_for_player

ACTIONS = ("start", "push", "calm", "pause", "resume", "end")
_ALIASES = {"worsen": "push", "ease": "calm", "stop": "pause", "continue": "resume", "finish": "end"}


def _shown(row: Dict[str, Any]) -> str:
    return row["title"] or ("Something still too quiet to notice" if row["stage"] == STAGES[0] else "Something nobody has a name for")


def _find(context: dict, words: str) -> tuple[Dict[str, Any], str]:
    """The storyline the words begin with, by number or title, and the words after it."""
    listed = list_for_player(context)["storylines"]
    first, _, rest = words.partition(" ")
    if first.rstrip(".:").isdigit():
        row = next((r for r in listed if r["n"] == int(first.rstrip(".:"))), None)
        if row:
            return row, rest.strip()
    low = words.casefold().strip('"“”')
    for row in sorted(listed, key=lambda r: -len(r["title"])):
        title = row["title"].casefold()
        if title and low.startswith(title):
            return row, words.strip('"“”')[len(title):].strip(' "“”:,-')
    raise LookupError("No storyline by that name or number. /storyline lists them.")


def _mentioned(context: dict, text: str) -> tuple[List[str], List[str]]:
    """People, groups and places of the world that the player's own words name."""
    from engine.factions import factions_from_context
    from engine.story_objects import _phrase_in

    state = context.get("state_manager")
    people = [clean(c.get("name")) for c in (getattr(state, "characters", None) or {}).values() if isinstance(c, dict) and not c.get("is_player")]
    who = [n for n in dict.fromkeys([*people, *(f["name"] for f in factions_from_context(context))]) if n and _phrase_in(text, n)]
    places = [clean(p.get("name")) for p in getattr(state, "locations", None) or [] if isinstance(p, dict)]
    return who, [p for p in dict.fromkeys(places) if p and _phrase_in(text, p)]


def _start(context: dict, words: str) -> str:
    if not words:
        raise ValueError("Say what it is about: /storyline start The well is running dry")
    lines = record.book_of(context)["lines"]
    low = words.casefold().strip('"“”')
    for row in authored_storylines(context):
        if low in (row["title"].casefold(), row["id"].casefold()):
            if lines.get(row["id"], {}).get("status", "over") != "over":
                raise ValueError(f"{row['title']} is already under way.")
            planned = _planned(row, 1)
            record.write_row(context, row["id"], "start", **{"def": row}, by="player", did=planned["happens"], signs=planned["signs"])
            return f"{row['title']} has begun."
    who, places = _mentioned(context, words)
    title = clean(words.split(":", 1)[0] if ":" in words[:60] else words, 60)
    line = normalize_storyline({"title": title, "about": words, "who": who, "places": places})
    n = 1 + sum(1 for key in lines if key.startswith("yours_"))
    record.write_row(context, f"yours_{n}", "start", **{"def": line}, by="player")
    return f"{line['title']} has begun. It grows as story time passes."


def change(context: dict, action: str, words: str = "") -> str:
    """Do it and say what was done. LookupError or ValueError explains what was wrong."""
    action = _ALIASES.get(action.casefold(), action.casefold())
    if action not in ACTIONS:
        raise ValueError("Use /storyline start, push, calm, pause, resume or end.")
    if not switched_on(context) or not record.session_of(context):
        raise ValueError("Storylines are switched off here.")
    words = clean(words, 900)
    if action == "start":
        return _start(context, words)
    row, rest = _find(context, words)
    line = record.book_of(context)["lines"][row["id"]]
    name, step = _shown(row), line["goal"] or line["step"]
    if line["status"] == "over":
        raise ValueError(f"{name} is already over.")
    if action in ("pause", "resume"):
        if (line["status"] == "paused") == (action == "pause"):
            raise ValueError(f"{name} is {'already paused' if action == 'pause' else 'not paused'}.")
        record.write_row(context, line["id"], action, by="player")
        return f"{name} {'stands still until you resume it' if action == 'pause' else 'goes on'}."
    if action == "end" and rest:
        record.write_row(context, line["id"], "end", did=rest, signs=rest, by="player")
        return f"{name} is over."
    goal = {"push": step + 1, "calm": max(1, step - 1), "end": record.OVER}[action]
    if goal == line["step"] and line["goal"] is None:
        raise ValueError(f"{name} is as quiet as it gets. /storyline end finishes it.")
    record.write_row(context, line["id"], "nudge", goal=goal, by="player")
    if goal >= record.OVER:
        return f"{name} comes to its end. How it went shows with the next reply."
    return f"{name} moves to {STAGES[min(goal, len(STAGES)) - 1]}. What happened shows with the next reply."


def as_text(context: dict) -> str:
    """The list for ``/storyline``."""
    data = list_for_player(context)
    if not data["on"]:
        return "Storylines are switched off here."
    lines = [
        f"{row['n']}. {_shown(row)} ({row['stage'] if row['status'] != 'paused' else 'Paused'})" + (f": {row['signs']}" if row["signs"] else "")
        for row in data["storylines"]
    ]
    if data["waiting"]:
        lines.append(f"Not started: {'; '.join(data['waiting'])}")
    return "\n".join(lines) or "Nothing is building up yet. /storyline start and a few words begin something."


def run(context: dict, rest: str) -> str:
    action, _, words = rest.strip().partition(" ")
    if not action or action.casefold() == "list":
        return as_text(context)
    try:
        return change(context, action, words.strip())
    except (LookupError, ValueError) as ex:
        return str(ex)
