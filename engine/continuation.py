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
        f"{player} is still present and listening without taking a new turn. "
        "Continue directly from the anchor with NPC speech, reactions, the room, or a quiet beat."
    )
    if anchor:
        return (
            "<continuation>\n"
            "<anchor_narration>\n"
            f"{_escape_xml_text(anchor)}\n"
            "</anchor_narration>\n"
            f"{autonomy}\n"
            "Carry forward any unfinished address, ongoing conversation, or tension into the next moment.\n"
            "</continuation>"
        )
    return (
        "<continuation>\n"
        f"{autonomy}\n"
        "Continue directly from the last narrator beat in <history>, carrying forward any unfinished "
        "address, reaction, or quiet moment.\n"
        "</continuation>"
    )


def continuation_directive_block(player_name: str = "") -> str:
    player = str(player_name or "the player character").strip()
    return (
        f"Continuation beat: {player} is listening without taking a new action; "
        "carry forward the unfinished address, reaction, or quiet moment.\n"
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
    """Hint so the narrator closes the beat cleanly without inventing a clock jump.

    With no ``user_input`` (continuation / tests), always emit. On a normal
    turn, only emit when the line looks like a cut.
    """
    body = (
        "Closing beat: when the player character goes to sleep, leaves, or ends the waking moment, "
        "close the scene cleanly instead of lingering or skipping ahead to a dream or the next morning "
        "(Python owns the clock unless the player explicitly requested a time skip).\n"
    )
    if user_input is None:
        return body
    text = str(user_input).lower()
    if any(token in text for token in _TIME_CUT_TRIGGERS):
        return body
    return ""
