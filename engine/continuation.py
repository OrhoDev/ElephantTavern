"""Scene continuation turns (player off-screen; NPCs and environment advance)."""

from __future__ import annotations

from typing import Any, List

from engine.user_input_segments import _escape_xml_text

CONTINUATION_SENTINEL = "__continue_scene__"


def is_continuation_turn(context_or_input: Any) -> bool:
    if isinstance(context_or_input, dict):
        return bool(context_or_input.get("_continuation_turn"))
    token = str(context_or_input or "").strip()
    return token == CONTINUATION_SENTINEL


def begin_continuation_turn(context: dict, anchor_narration: str = "") -> str:
    anchor = str(anchor_narration or "").strip()
    context["_continuation_turn"] = True
    if anchor:
        context["_continuation_anchor"] = anchor
    else:
        context.pop("_continuation_anchor", None)
    return CONTINUATION_SENTINEL


def end_continuation_turn(context: dict) -> None:
    context.pop("_continuation_turn", None)
    context.pop("_continuation_anchor", None)


def last_narration_from_history(history: List[Any]) -> str:
    from engine.turn_history import normalize_history_entry

    for row in reversed(history or []):
        entry = normalize_history_entry(row) if not isinstance(row, dict) else row
        if str(entry.get("role") or "").strip().lower() == "narrator":
            return str(entry.get("content") or "").strip()
    return ""


def capture_pending_narration(context: dict) -> str:
    pending = context.get("_pending_turn")
    if isinstance(pending, dict):
        narr = str(pending.get("narration") or "").strip()
        if narr:
            return narr
    return last_narration_from_history(context.get("history") or [])


def format_continuation_user_action(anchor: str = "", player_name: str = "") -> str:
    anchor = str(anchor or "").strip()
    player = str(player_name or "the player character").strip()
    autonomy = (
        f"CRITICAL: You are FORBIDDEN from writing {player}'s spoken dialogue, "
        f"internal thoughts, or voluntary physical actions. {player} is completely "
        "absent from this turn. Focus ONLY on NPCs and the environment."
    )
    if anchor:
        return (
            "<continuation>\n"
            "<anchor_narration>\n"
            f"{_escape_xml_text(anchor)}\n"
            "</anchor_narration>\n"
            f"{autonomy}\n"
            "Continue the scene from the anchor: advance NPC dialogue, reactions, "
            "and the environment. Do not repeat the anchor verbatim.\n"
            "</continuation>"
        )
    return (
        "<continuation>\n"
        f"{autonomy}\n"
        "Continue from the last narrator line in <history>. Advance NPC dialogue, "
        "reactions, and the environment.\n"
        "</continuation>"
    )


def continuation_directive_block(player_name: str = "") -> str:
    player = str(player_name or "the player character").strip()
    return (
        f"0c. CONTINUATION: {player} is OFF-SCREEN this turn. You MUST NOT write "
        f"{player}'s dialogue, thoughts, or voluntary actions. Focus entirely on "
        "NPCs advancing the scene — pick up unfinished lines, reactions, and tension. "
        "Do not stall or re-describe the same closing moment.\n"
    )


def time_cut_directive_block() -> str:
    """Standing hint so the narrator does not linger after a cut-point, or invent a skip."""
    return (
        "0d. TIME CUTS: If the player character has gone to sleep, left, or otherwise "
        "ended the waking moment, do not linger watching them. Close the scene. Do not "
        "write the next morning or a dream unless the player used skip language "
        "(/pass, /time, 'the next morning'). Python owns the clock.\n"
    )
