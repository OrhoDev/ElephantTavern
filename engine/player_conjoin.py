"""Merge portable persona (mind) onto world PC (body) for play."""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional

# Voice / identity — from persona when present.
_MIND_TEXT_FIELDS = (
    "personality",
    "psychology_and_rp",
    "speech_style",
    "background",
    "appearance",
    "mes_example",
    "example_dialogue",
    "first_message",
)

# Mechanics / world container — always from body.
_BODY_FIELDS = (
    "character_id",
    "char_key",
    "name",
    "state",
    "base_techniques",
    "goals",
    "enemies",
    "inventory",
    "combat_behavior",
    "world_fields",
)


def _clean_str(value: Any) -> str:
    return str(value or "").strip()


def should_conjoin_persona_body(
    *,
    user_character_id: str,
    persona_id: str,
    body: Optional[dict],
    mind: Optional[dict],
) -> bool:
    """True when init should merge a separate persona onto a world PC shell."""
    pid = _clean_str(persona_id).lower()
    ut = _clean_str(user_character_id).lower()
    if not pid or not ut or not isinstance(body, dict) or not isinstance(mind, dict):
        return False
    if ut == pid:
        return False
    body_id = _clean_str(body.get("character_id") or body.get("char_key")).lower()
    if body_id == pid:
        return False
    if str(body.get("type") or "").strip().lower() == "persona":
        st = body.get("state") if isinstance(body.get("state"), dict) else {}
        has_mechanics = bool(body.get("base_techniques")) or bool(st.get("stats"))
        if not has_mechanics:
            return False
    return True


def conjoin_persona_and_character(
    body: Dict[str, Any],
    mind: Dict[str, Any],
    *,
    persona_id: str = "",
) -> Dict[str, Any]:
    """
    Build the runtime player row: world PC mechanics + persona voice/psyche.

    Body keeps canonical ``character_id`` / ``name`` (world roster token).
    Mind overlays non-empty voice fields and portrait.
    """
    if not isinstance(body, dict):
        body = {}
    if not isinstance(mind, dict):
        mind = {}

    out: Dict[str, Any] = copy.deepcopy(body)

    for key in _MIND_TEXT_FIELDS:
        val = _clean_str(mind.get(key))
        if val:
            out[key] = val

    if not _clean_str(out.get("mes_example")) and _clean_str(mind.get("example_dialogue")):
        out["mes_example"] = _clean_str(mind.get("example_dialogue"))

    portrait = mind.get("portrait")
    if portrait:
        out["portrait"] = portrait

    for key in _BODY_FIELDS:
        if key not in body:
            continue
        if key == "state":
            out["state"] = copy.deepcopy(body.get("state") or {})
        else:
            out[key] = copy.deepcopy(body[key]) if isinstance(body[key], (dict, list)) else body[key]

    out["type"] = "character"
    out["conjoined"] = True
    pid = _clean_str(persona_id)
    if pid:
        out["persona_id"] = pid

    return out
