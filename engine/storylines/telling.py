"""What the narrator, the analyst and the player get to see of the storylines.

The narrator gets the signs that can be noticed, and what is behind them only for the people
in the scene who are part of it. It decides whether any of it reaches the scene, and it is
never told to bring anybody in. The player's list does not give away what is still quiet.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set

from engine.storylines import record
from engine.storylines.authored import BY_HAND, STAGES, authored_storylines, clean
from engine.storylines.moves import DAY, switched_on
from engine.tuning import knob

_MAX_SIGNS = 4
_MAX_KNOWN = 3
_MAX_OLD = 2
_OLD_DAYS = 30


def _near(context: dict) -> Set[str]:
    """The place of the scene, what it lies in, and what lies in it."""
    from engine.location.tree import build_location_index, loose_location_key

    scene = context.get("scene")
    here = loose_location_key(scene.get("name") if isinstance(scene, dict) else scene)
    rows = getattr(context.get("state_manager"), "locations", None) or []
    index = build_location_index(rows)

    def _above(key: str) -> List[str]:
        chain: List[str] = []
        while key and key not in chain:
            chain.append(key)
            node = index.get(key)
            key = loose_location_key(node["parent"]) if node else ""
        return chain

    own = _above(here)
    inside = [key for key in index if here and here in _above(key)]
    near = {*own, *inside}
    for key in list(near):
        if key in index:
            near |= {loose_location_key(index[key]["name"]), loose_location_key(index[key]["id"])}
    return near - {""}


def _is_near(line: Dict[str, Any], near: Set[str]) -> bool:
    from engine.location.tree import loose_location_key

    return not line["places"] or any(loose_location_key(place) in near for place in line["places"])


def _part_of_it(context: dict, line: Dict[str, Any], scene_names: Sequence[str]) -> List[str]:
    """The people in the scene who are behind this storyline. Never the player."""
    from engine.context.runtime import is_session_player
    from engine.factions import _is_named, factions_from_context, is_member
    from engine.secrets import token_matches_character

    here = {str(name).strip().casefold() for name in scene_names or []}
    factions = factions_from_context(context)
    out: List[str] = []
    for card in context.get("characters") or []:
        name = clean(card.get("name")) if isinstance(card, dict) else ""
        if not name or name.casefold() not in here or is_session_player(card, context):
            continue
        for token in line["who"]:
            faction = next((f for f in factions if _is_named(f, token)), None)
            if is_member(faction, card, context) if faction else token_matches_character(token, card):
                out.append(name)
                break
    return out


def storylines_section(context: Optional[dict], scene_names: Sequence[str]) -> str:
    from engine.goal_moves import story_minutes
    from engine.message_format import neutralize_prompt_markup

    if not switched_on(context):
        return ""
    lines = list(record.book_of(context)["lines"].values())
    if not lines:
        return ""
    turn, near, now = int(context.get("turn_count") or 0), _near(context), story_minutes(context)
    signs: List[str] = []
    known: List[str] = []
    old = 0
    for line in reversed(lines):  # the newest first
        over, close = line["status"] == "over", _is_near(line, near)
        fresh = 0 <= turn - line["moved_turn"] <= knob("goals.news")
        gone_by = over and not fresh
        if gone_by and (old >= _MAX_OLD or now - line["since"] > _OLD_DAYS * DAY):
            continue
        if line["signs"] and (close or fresh):
            old += gone_by
            where = ("Over for a while now: " if gone_by else "Just over: " if over else "") if close else f"Heard from {' and '.join(line['places'][:2])}: "
            signs.append(f"- {where}{line['signs']}")
        for name in _part_of_it(context, line, scene_names):
            if over and not fresh:
                continue
            latest = f" Latest: {line['deeds'][-1]['did']}" if line["deeds"] else ""
            known.append(f"- {name} is part of it and knows: {line['about'] or line['title']}{latest}")
    if not signs and not known:
        return ""
    return neutralize_prompt_markup("\n".join((
        "[STORYLINES]",
        "Trouble in this world that goes its own way. What people here could notice or have heard is listed. "
        "Let it show only where it fits the moment, and do not list it. It brings nobody into the scene. "
        "Nobody knows what is behind it unless they are named as part of it, and those people have their own reasons to keep quiet.",
        *signs[:_MAX_SIGNS], *known[:_MAX_KNOWN],
    )))


def open_for_analyst(context: Optional[dict]) -> List[Dict[str, str]]:
    """Storylines a scene could change, with what the analyst needs to recognize that."""
    if not switched_on(context):
        return []
    from engine.secrets import redact_secret_bodies

    out = []
    for line in record.book_of(context)["lines"].values():
        if line["status"] != "running":
            continue
        latest = " ".join(filter(None, (line["deeds"][-1]["did"] if line["deeds"] else "", line["signs"])))
        out.append({
            "id": line["id"],
            "text": redact_secret_bodies(f"{line['title']}. {clean(line['about'], 300)} Now: {clean(latest, 260) or 'nothing yet.'}", context),
        })
    return out[-6:]


def analyst_block(context: Optional[dict]) -> str:
    rows = open_for_analyst(context)
    if not rows:
        return ""
    return (
        "\nOPEN STORYLINES (type storyline, only when the narration itself shows one getting worse, getting better, "
        "or being settled for good; talk, plans and offers change nothing, but a deal that somebody behind it agrees to does; evidence: one sentence copied word for word from the narration; "
        "outcome: for settled, one sentence on how it ended):\n"
        + "\n".join(f"- {row['id']}: {row['text']}" for row in rows)
        + "\n"
    )


def _gives_away(context: Optional[dict], line: Dict[str, Any]) -> bool:
    """It grew from a secret the player's character does not know, and its title may tell it."""
    from engine.secrets import session_player_character, visible_secrets_for_client

    kind, _, secret_id = line["seed"].partition(":")
    if kind != "secret":
        return False
    return secret_id not in {row["id"] for row in visible_secrets_for_client(context, session_player_character(context))}


def list_for_player(context: Optional[dict]) -> Dict[str, Any]:
    """Numbered as the commands count them."""
    if not switched_on(context):
        return {"on": False, "storylines": [], "waiting": []}
    book = record.book_of(context)
    out = []
    for n, line in enumerate(book["lines"].values(), 1):
        step = line["goal"] or line["step"]
        hidden = step == 1 and line["step"] == 1 and line["by"] != "player"
        out.append({
            "n": n,
            "id": line["id"],
            "title": "" if hidden or _gives_away(context, line) else line["title"],
            "stage": "Over" if step >= record.OVER else STAGES[step - 1],
            "status": line["status"],
            "changing": bool(line["goal"]),
            "signs": "" if hidden else line["signs"],
        })
    waiting = [
        row["title"] for row in authored_storylines(context)
        if row["id"] not in book["lines"] and (row["starts"] == BY_HAND or (book["begun"] is not None and not book["auto"]))
    ]
    return {"on": True, "storylines": out, "waiting": waiting}
