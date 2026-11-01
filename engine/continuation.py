"""Scene continuation turns — no new player line; scene may still address the PC."""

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
        f"CRITICAL: {player} is still in the scene and took no new turn. "
        "Continue from the anchor: NPC speech, reactions, and the room."
    )
    if anchor:
        return (
            "<continuation>\n"
            "<anchor_narration>\n"
            f"{_escape_xml_text(anchor)}\n"
            "</anchor_narration>\n"
            f"{autonomy}\n"
            "Pick up unfinished address to the PC, ongoing speeches, or tension "
            "and land them. Environment and silence are valid beats (kernel rule 5). "
            "Write the next moment after the anchor.\n"
            "</continuation>"
        )
    return (
        "<continuation>\n"
        f"{autonomy}\n"
        "Continue from the last narrator line in <history>. Unfinished speech to the "
        "PC may keep going or conclude. Reactions, the room, and silence are valid.\n"
        "</continuation>"
    )


def continuation_directive_block(player_name: str = "") -> str:
    player = str(player_name or "the player character").strip()
    return (
        f"0c. CONTINUATION: {player} is listening and sent no new action. "
        "Finish the address to them, continue the speech, or land the beat. "
        "The room and silence count (kernel rule 5). Write the next moment.\n"
    )


_TIME_CUT_TRIGGERS = (
    "sleep",
    "go to bed",
    "went to bed",
    "/pass",
    "/time",
    "next morning",
    "i leave",
    "walk out",
    "head home",
    "pass out",
)


def time_cut_directive_block(user_input: str | None = None) -> str:
    """Hint so the narrator does not linger after a cut, or invent a skip.

    With no ``user_input`` (continuation / tests), always emit. On a normal
    turn, only emit when the line looks like a cut.
    """
    body = (
        "0d. TIME CUTS: If the player character has gone to sleep, left, or otherwise "
        "ended the waking moment, do not linger watching them. Close the scene. Do not "
        "write the next morning or a dream unless the player used skip language "
        "(/pass, /time, 'the next morning'). Python owns the clock.\n"
    )
    if user_input is None:
        return body
    text = str(user_input).lower()
    if any(token in text for token in _TIME_CUT_TRIGGERS):
        return body
    return ""
