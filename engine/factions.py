"""Authored factions: who belongs, what they want, who they stand with and against.

``worlds/<id>/factions.json`` is the baseline and nothing here writes to it during play.
Membership does two jobs. The narrator and the planner are told about the groups of the
people in the scene, and a faction named as a secret's audience stands for its members.
A faction never puts anyone in a scene.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

PLAYER_TOKEN = "{{user}}"
_NAME_LISTS = ("members", "allies", "enemies")
_MAX_SHOWN = 4
_MAX_OTHER_MEMBERS = 6
_DESCRIPTION_CHARS = 240
_GOALS_CHARS = 180


def _clean(raw: Any) -> str:
    return " ".join(str(raw or "").split())


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def normalize_factions_list(raw: Any) -> List[Dict[str, Any]]:
    from engine.secrets import normalize_audiences

    if isinstance(raw, dict):
        raw = raw.get("factions")
    out: List[Dict[str, Any]] = []
    ids: set[str] = set()
    names: set[str] = set()
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        name = _clean(row.get("name"))
        if not name or name.casefold() in names:
            continue
        base = _clean(row.get("id")) or re.sub(r"\W+", "_", name.casefold()).strip("_") or name
        fid, n = base, 2
        while fid.casefold() in ids:
            fid, n = f"{base}_{n}", n + 1
        names.add(name.casefold())
        ids.add(fid.casefold())
        goals = row.get("goals")
        faction: Dict[str, Any] = {
            "id": fid,
            "name": name,
            "description": str(row.get("description") or "").strip(),
            "goals": "; ".join(_clean(g) for g in goals if _clean(g)) if isinstance(goals, list) else str(goals or "").strip(),
        }
        for key in _NAME_LISTS:
            faction[key] = [t for t in normalize_audiences(row.get(key)) if key == "members" or t.casefold() != name.casefold()]
        out.append(faction)
    return out


def factions_from_context(context: Optional[dict]) -> List[Dict[str, Any]]:
    sm = context.get("state_manager") if isinstance(context, dict) else None
    rows = getattr(sm, "factions", None)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _is_named(faction: Dict[str, Any], token: Any) -> bool:
    needle = _clean(token).casefold()
    return bool(needle) and needle in (str(faction.get("name") or "").casefold(), str(faction.get("id") or "").casefold())


def is_member(faction: Dict[str, Any], character: Optional[dict], context: Optional[dict]) -> bool:
    from engine.context.runtime import is_session_player
    from engine.secrets import token_matches_character

    if not isinstance(character, dict):
        return False
    for token in faction.get("members") or []:
        if token == PLAYER_TOKEN:
            if is_session_player(character, context):
                return True
        elif token_matches_character(token, character):
            return True
    return False


def _names_a_character(context: dict, token: str) -> bool:
    from engine.secrets import token_matches_character

    sm = context.get("state_manager")
    cards = getattr(sm, "characters", None)
    roster = list(context.get("characters") or [])
    if isinstance(cards, dict):
        if any(str(key).casefold() == token.casefold() for key in cards):
            return True
        roster.extend(cards.values())
    return any(token_matches_character(token, char) for char in roster)


def expand_audiences(context: Optional[dict], audiences: Iterable[str]) -> List[str]:
    """Add the members of every faction named here. A person with the same name stays one person."""
    from engine.secrets import normalize_audiences, session_player_character

    tokens = list(audiences or [])
    factions = factions_from_context(context)
    if not factions:
        return tokens
    out = list(tokens)
    for token in tokens:
        faction = next((f for f in factions if _is_named(f, token)), None)
        if faction is None or _names_a_character(context, token):
            continue
        for member in faction.get("members") or []:
            if member == PLAYER_TOKEN:
                member = str((session_player_character(context) or {}).get("name") or "").strip()
            # "world" means everybody, and a member list cannot say that.
            if member and member.casefold() != "world":
                out.append(member)
    return normalize_audiences(out)


def _ties(faction: Dict[str, Any], factions: List[Dict[str, Any]]) -> List[str]:
    parts: List[str] = []
    for key, own, theirs in (
        ("allies", "Allied with", "an ally"),
        ("enemies", "Against", "an enemy"),
    ):
        listed = [next((f["name"] for f in factions if _is_named(f, t)), t) for t in faction.get(key) or []]
        if listed:
            parts.append(f"{own} {', '.join(listed)}.")
        one_sided = [
            other["name"]
            for other in factions
            if other is not faction
            and other["name"] not in listed
            and any(_is_named(faction, token) for token in other.get(key) or [])
        ]
        if one_sided:
            parts.append(f"{' and '.join(one_sided)} count{'s' if len(one_sided) == 1 else ''} them {theirs}.")
    return parts


def faction_summary(faction: Dict[str, Any], factions: List[Dict[str, Any]]) -> str:
    """One line: what it is, what it wants, who it stands with."""
    parts = [f"{faction['name']}:"]
    description = _clip(_clean(faction.get("description")), _DESCRIPTION_CHARS)
    if description:
        parts.append(description if description[-1] in ".!?…" else f"{description}.")
    goals = _clip(_clean(faction.get("goals")), _GOALS_CHARS).rstrip(".")
    if goals:
        parts.append(f"Wants: {goals}.")
    parts.extend(_ties(faction, factions))
    return " ".join(parts) if len(parts) > 1 else str(faction["name"])


def factions_of(context: Optional[dict], character: Optional[dict]) -> List[Dict[str, Any]]:
    return [f for f in factions_from_context(context) if is_member(f, character, context)]


def factions_around(factions: List[Dict[str, Any]], character: Optional[dict]) -> List[Dict[str, Any]]:
    """The groups of one person, then the ones those stand with or against, whoever says so."""
    own = [f for f in factions if is_member(f, character, None)]
    tied = [
        f for f in factions
        if f not in own and any(
            _is_named(theirs, token) for mine in own for one, theirs in ((mine, f), (f, mine))
            for key in ("allies", "enemies") for token in one.get(key) or []
        )
    ]
    return own + tied


def intent_faction_line(context: Optional[dict], character: Optional[dict]) -> str:
    """For the planner: the groups this one person answers to."""
    from engine.secrets import redact_secret_bodies

    factions = factions_from_context(context)
    mine = [faction_summary(f, factions) for f in factions_of(context, character)[:_MAX_SHOWN]]
    return redact_secret_bodies(" ".join(mine), context) if mine else ""


def narrator_faction_block(context: Optional[dict]) -> str:
    """The groups of the people in this scene. Empty when nobody here belongs to one."""
    from engine.prompt_markup import prompt_xml_block
    from engine.secrets import redact_secret_bodies, token_matches_character

    factions = factions_from_context(context)
    if not factions:
        return ""
    cast = [c for c in context.get("characters") or [] if isinstance(c, dict) and str(c.get("name") or "").strip()]
    present: List[tuple[Dict[str, Any], List[dict]]] = []
    for faction in factions:
        here = [c for c in cast if is_member(faction, c, context)]
        if here:
            present.append((faction, here))
    # The groups with the most people here come first, so a big cast drops the least.
    present.sort(key=lambda pair: -len(pair[1]))
    lines: List[str] = []
    for faction, here in present[:_MAX_SHOWN]:
        away = [
            _display_name(context, token)
            for token in faction.get("members") or []
            if token != PLAYER_TOKEN and not any(token_matches_character(token, c) for c in here)
        ]
        who = f"Here: {', '.join(str(c['name']).strip() for c in here)}."
        if away:
            more = len(away) - _MAX_OTHER_MEMBERS
            who += f" Not here: {', '.join(away[:_MAX_OTHER_MEMBERS])}{f' and {more} more' if more > 0 else ''}."
        lines.append(redact_secret_bodies(f"- {faction_summary(faction, factions)} {who}", context))
    if not lines:
        return ""
    body = (
        "Groups the people in this scene belong to. Loyalty shapes how they speak and what they want. "
        "It does not bring in anyone who is not here.\n" + "\n".join(lines)
    )
    return prompt_xml_block("factions", body, trailing_newlines=1)


def _display_name(context: dict, token: str) -> str:
    """A member may be listed by card id. The prompt shows the name."""
    from engine.secrets import token_matches_character

    cards = getattr(context.get("state_manager"), "characters", None)
    for key, card in (cards.items() if isinstance(cards, dict) else ()):
        if isinstance(card, dict) and (str(key).casefold() == token.casefold() or token_matches_character(token, card)):
            return str(card.get("name") or token).strip() or token
    return token
