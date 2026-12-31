"""Scene continuation turns — no new player line; scene may still address the PC."""

from __future__ import annotations

from typing import Any, List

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
        f"{player} is still present and listening without taking a new turn. Go on with the scene: "
        "what people say or do next, the room, or a quiet beat."
    )
    if anchor:
        from engine.turn_history import reveal_speech_tags_for_prompt

        return (
            "<continuation>\n"
            "<anchor_narration>\n"
            f"{reveal_speech_tags_for_prompt(anchor)}\n"
            "</anchor_narration>\n"
            f"{autonomy}\n"
            "Pick up where the anchor stops and carry forward whatever is unfinished in it.\n"
            "</continuation>"
        )
    return (
        "<continuation>\n"
        f"{autonomy}\n"
        "Pick up where the last narrator beat in <history> stops and carry forward whatever is unfinished in it.\n"
        "</continuation>"
    )
