"""Which pronouns a person goes by, and the line that tells a model.

The author says it on the card. Nothing here reads them out of a name or out of prose:
a person whose card says nothing gets no line.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

_BY_GENDER = {
    **dict.fromkeys(("woman", "female", "girl", "f"), "she/her"),
    **dict.fromkeys(("man", "male", "boy", "m"), "he/him"),
    **dict.fromkeys(("nonbinary", "non-binary", "non binary", "enby", "nb", "agender"), "they/them"),
}
_MOST_PEOPLE = 16


def pronouns_of(row: Optional[Dict[str, Any]]) -> str:
    """The card's ``pronouns``. A card with only a ``gender`` gets the usual ones for it."""
    if not isinstance(row, dict):
        return ""
    own = " ".join(str(row.get("pronouns") or "").split())[:40]
    if own:
        return own
    gender = " ".join(str(row.get("gender") or "").split())
    return gender[:40] if "/" in gender else _BY_GENDER.get(gender.casefold(), "")


def _card_now(context: Dict[str, Any], row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The card as the author has it now. A chat plays on with the copy it started with."""
    from engine.character_storage import load_library_character
    from engine.dm_sandbox import is_character_dm_session
    from engine.studio.library_manager import load_character

    cid = str(row.get("character_id") or row.get("char_key") or "").strip()
    home = getattr(context.get("state_manager"), "world_name", "")
    if is_character_dm_session(context):  # its own world only holds a copy of the card
        home = context.get("source_world_id") or context.get("target_world_id") or "standalone"
    if not cid:
        return None
    try:
        return load_character(str(home), cid) or load_library_character(cid)
    except (OSError, ValueError):
        return None


def pronouns_now(context: Any, row: Dict[str, Any]) -> str:
    """So that an author who corrects a card in the middle of a story is heard."""
    card = _card_now(context, row) if isinstance(context, dict) else None
    return pronouns_of(card if isinstance(card, dict) and card.get("name") == row.get("name") else row)


def pronoun_line(context: Any, text: str, *, extra: Iterable[Any] = (), skip: Iterable[str] = ()) -> str:
    """``Pronouns: Pell Dray they/them; Kesh he/him.`` for the people ``text`` names, or ''."""
    if not isinstance(context, dict):
        return ""
    world = getattr(context.get("state_manager"), "characters", None) or {}
    here = [row for row in context.get("characters") or [] if isinstance(row, dict)]
    rows = [*here, *(world.values() if isinstance(world, dict) else [])]
    hay = "\n".join([str(text or ""), *(str(name or "") for name in extra)]).casefold()
    done = {str(name or "").strip().casefold() for name in skip}
    shown: List[str] = []
    for i, row in enumerate(rows):
        name = " ".join(str(row.get("name") or "").split()) if isinstance(row, dict) else ""
        key = name.casefold()
        if not name or key in done or key not in hay:
            continue
        done.add(key)
        said = pronouns_now(context, row) if i < len(here) else pronouns_of(row)
        if said:
            shown.append(f"{name} {said}")
    return f"Pronouns: {'; '.join(shown[:_MOST_PEOPLE])}." if shown else ""
