"""
Deterministic pre-referee checks.

The LLM referee is asked three different questions: does this action use an ability the
character does not have, is it physically impossible in the current scene, and does it
violate a natural-language hard rule. Only the third needs a model.

Technique permission, requirements, cooldown, and energy are already enforced in Python
by the combat stage. What that stage does not cover is a character who cannot act at all
attempting a non-technique action, because its gates only run once an action has been
matched to a known technique. That gap is what this module closes.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

INCAPACITATED_CONDITIONS = frozenset(
    {"unconscious", "incapacitated", "dead", "knocked out", "ko", "asleep", "paralyzed"}
)


def _conditions(character: Dict[str, Any]) -> set:
    state = character.get("state") or {}
    raw = state.get("conditions")
    out = set()
    if isinstance(raw, str):
        raw = raw.split(",")
    if isinstance(raw, (list, tuple, set)):
        for item in raw:
            text = str(item or "").strip().lower()
            if text:
                out.add(text)
    return out


def incapacitation_reason(character: Optional[Dict[str, Any]]) -> Optional[str]:
    """
    Why this character cannot act, or None if they can.

    Reuses the status catalog's own ``block_techniques`` mechanic rather than inventing a
    second notion of "cannot act", so a world that authors its own paralysis status gets
    the same treatment as the built-ins.
    """
    if not isinstance(character, dict):
        return None

    state = character.get("state") or {}
    stats = state.get("stats") or {}

    for condition in _conditions(character):
        if condition in INCAPACITATED_CONDITIONS:
            return condition

    try:
        from engine.status_mechanics import status_blocks_techniques

        blocker = status_blocks_techniques(state.get("status_effects"))
        if blocker:
            return str(blocker).strip().lower()
    except Exception:
        pass

    try:
        hp = int(stats.get("hp"))
    except (TypeError, ValueError):
        hp = None
    if hp is not None and hp <= 0 and "max_hp" in stats:
        return "incapacitated"

    return None


def check_actor_can_act(character: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Block payload when the acting character is incapacitated, else None.

    Shaped like a hard-rule violation so the pipeline renders it through the same blocked
    turn path, and so the block happens before narration and before any state mutation.
    """
    reason = incapacitation_reason(character)
    if not reason:
        return None
    name = str((character or {}).get("name") or "This character").strip() or "This character"
    return {
        "blocked": True,
        "reason": "incapacitated",
        "rule": "",
        "message": f"{name} is {reason} and cannot act. Recover first, or act as someone else.",
    }


def evaluate(
    context: Dict[str, Any],
    character: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    Run every deterministic referee check. Returns the first block payload, or None.

    Honours ``systems.rules_validation`` so a session that has turned rule enforcement
    off is not silently still enforcing some of it.
    """
    systems = (context or {}).get("systems") or {}
    if systems.get("rules_validation") is False:
        return None
    return check_actor_can_act(character)
