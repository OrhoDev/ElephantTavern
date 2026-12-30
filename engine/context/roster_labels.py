"""Roster identity helpers: player match, labels, scene NPC lists."""

import re
from typing import Optional

from engine.name_ids import name_words

# Possessive "'s" is not part of the name. Same token idea as the analyst firewall.
_POSSESSIVE_RE = re.compile(r"['’]s\b", re.IGNORECASE)


def _sort_scene_characters(characters):
    """Deterministic roster order across turns (stable prompts, reproducible combat lines)."""
    if not characters:
        return []
    return sorted(characters, key=lambda c: (c.get("name") or "").lower())


def _identity_tokens(value: str) -> list[str]:
    """Full normalized name, split into whole tokens.

    ``Kesh`` is one token of ``Guild Officer Kesh``. ``ice`` is not a token of
    ``Alice``. Underscores split so an id slug compares with the display name.
    """
    folded = str(value or "").strip().casefold().replace("’", "'")
    folded = _POSSESSIVE_RE.sub(" ", folded)
    return name_words(folded)


def character_matches_user_token(character: Optional[dict], user_token: str) -> bool:
    """True if this roster row is the person named by ``user_token``.

    Matches a character id, the full display name, or one whole token of that
    name. ``ice`` matches Ice. It does not match Alice.
    """
    if not isinstance(character, dict) or not user_token:
        return False
    ut = str(user_token).strip()
    if not ut:
        return False
    cid = str(character.get("character_id") or character.get("char_key") or "").strip().casefold()
    if cid and cid == ut.casefold():
        return True
    name_tokens = _identity_tokens(str(character.get("name") or ""))
    query_tokens = _identity_tokens(ut)
    if not name_tokens or not query_tokens:
        return False
    if query_tokens == name_tokens:
        return True
    return len(query_tokens) == 1 and query_tokens[0] in name_tokens


def is_session_player(character: Optional[dict], context: Optional[dict] = None) -> bool:
    """True when this roster row is the human player, not an NPC."""
    if not isinstance(character, dict):
        return False
    if character.get("is_player"):
        return True
    ctx = context or {}
    ut = str(ctx.get("user_character") or "").strip()
    if ut and character_matches_user_token(character, ut):
        return True
    pid = str(ctx.get("persona_id") or "").strip()
    if pid and character_matches_user_token(character, pid):
        return True
    pcid = str(ctx.get("player_character_id") or "").strip()
    if pcid and character_matches_user_token(character, pcid):
        return True
    return False


def _normalize_user_display_name(raw: str) -> str:
    """
    Keep a readable player label for prompts.
    - "jordan_reed" -> "Jordan Reed"
    - "JORDAN REED" -> "Jordan Reed"
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.lower() == "you":
        return "You"
    had_underscore = "_" in s
    if had_underscore:
        s = s.replace("_", " ")
    letters = [ch for ch in s if ch.isalpha()]
    if letters and all(ch.isupper() for ch in letters):
        s = s.title()
    elif had_underscore and letters and all(ch.islower() for ch in letters):
        s = s.title()
    return s


def _active_match_rank(character: dict, user_token: str):
    """Exact display name, then exact id, then the longest name.

    A shorter embedded token (``ice`` inside ``Alice``) is not a match at all.
    When two real matches remain, the exact name wins over a longer name that
    only contains that token.
    """
    if not character_matches_user_token(character, user_token):
        return None
    ut = str(user_token).strip()
    cid = str(character.get("character_id") or character.get("char_key") or "").strip().casefold()
    name_tokens = _identity_tokens(str(character.get("name") or ""))
    query_tokens = _identity_tokens(ut)
    exact_name = bool(name_tokens) and query_tokens == name_tokens
    exact_id = bool(cid) and cid == ut.casefold()
    return (
        0 if exact_name else 1,
        0 if exact_id else 1,
        -len(" ".join(name_tokens)),
        " ".join(name_tokens),
    )


def get_active_character(context, name):
    if not name:
        return None
    name = name.strip()
    best = None
    best_rank = None
    for character in context["characters"]:
        if not isinstance(character, dict):
            continue
        rank = _active_match_rank(character, name)
        if rank is None:
            continue
        if best_rank is None or rank < best_rank:
            best = character
            best_rank = rank
    return best


def _scene_npcs(context: dict) -> list:
    """Non-player roster currently in the scene, including defeated/incapacitated."""
    out = []
    for c in (context.get("characters") or []):
        if not isinstance(c, dict):
            continue
        if is_session_player(c, context):
            continue
        out.append(c)
    return out


def _defeated_npcs(context: dict) -> list:
    from engine.combat_state import is_defeated

    return [c for c in _scene_npcs(context) if is_defeated(c)]


def _eligible_npcs(context: dict) -> list:
    from engine.combat_state import is_defeated

    return [c for c in _scene_npcs(context) if not is_defeated(c)]


def user_character_label_for_prompt(context: dict) -> str:
    """Display name for prompts and UI; keeps canonical id in user_character."""
    label = str(context.get("user_character_label") or "").strip()
    if label:
        return _normalize_user_display_name(label) or label
    uc = get_active_character(context, context.get("user_character") or "")
    n = str((uc or {}).get("name") or "").strip()
    if n:
        return _normalize_user_display_name(n) or n
    raw = str(context.get("user_character") or "").strip()
    return _normalize_user_display_name(raw) or "Player"


def ensure_user_character_label(context: dict, persona_name: str = "") -> None:
    """Populate user_character_label after init or load (persona display name wins)."""
    pn = str(persona_name or "").strip()
    if pn:
        context["user_character_label"] = _normalize_user_display_name(pn) or pn
        return
    if str(context.get("user_character_label") or "").strip():
        context["user_character_label"] = (
            _normalize_user_display_name(context.get("user_character_label")) or context.get("user_character_label")
        )
        return
    uc = get_active_character(context, context.get("user_character") or "")
    label = str((uc or {}).get("name") or "").strip()
    if not label:
        label = str(context.get("user_character") or "").strip()
    context["user_character_label"] = _normalize_user_display_name(label) or "Player"

