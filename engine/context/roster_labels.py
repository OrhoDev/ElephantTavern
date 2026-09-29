"""Roster identity helpers: player match, labels, scene NPC lists."""

from typing import Optional


def _sort_scene_characters(characters):
    """Deterministic roster order across turns (stable prompts, reproducible combat lines)."""
    if not characters:
        return []
    return sorted(characters, key=lambda c: (c.get("name") or "").lower())


def character_matches_user_token(character: Optional[dict], user_token: str) -> bool:
    """True if roster entry `character` is the player controlled by `user_token` (id, key, or display name)."""
    if not character or not user_token:
        return False
    ut = user_token.strip().lower()
    if not ut:
        return False
    cid = str(character.get("character_id") or character.get("char_key") or "").strip().lower()
    if cid and cid == ut:
        return True
    cname = str(character.get("name") or "").strip().lower()
    if not cname:
        return False
    if cname == ut:
        return True
    if ut in cname or cname in ut:
        return True
    return False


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
    - "joh_persona" -> "Joh Persona"
    - "JOH PERSONA" -> "Joh Persona"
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


def get_active_character(context, name):
    if not name:
        return None
    name = name.strip()
    for character in context["characters"]:
        if character_matches_user_token(character, name):
            return character
    return None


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


def _canon_id(name: str) -> str:
    return (name or "").strip().lower().replace(" ", "_")


def _dialogue_bank_active_ids(scene_npcs, roster_chars):
    """
    Exchange JSONL often uses roster keys (e.g. 'maki', 'yuta') while scene cards use display names
    ('Maki Zenin' -> maki_zenin). Include both so participant_mode subset/exact can match.
    """
    ids = set()
    roster_chars = roster_chars or {}
    for c in scene_npcs:
        name = (c or {}).get("name") or ""
        if not name:
            continue
        ids.add(_canon_id(name))
        low = name.strip().lower()
        for key, data in roster_chars.items():
            dname = (data.get("name") or "").strip().lower()
            if dname and dname == low:
                ids.add(_canon_id(key))
                break
    return list(ids)
