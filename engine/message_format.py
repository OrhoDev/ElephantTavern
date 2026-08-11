"""Shared RP message conventions for prompts and ingest."""

from __future__ import annotations

from engine.user_input_segments import (
    _escape_xml_text,
    format_segments_for_prompt,
    parse_user_input_segments,
    segments_have_markup,
    user_body_for_play,
)

MESSAGE_FORMAT_PROMPT_BLOCK = """<message_format>
Player lines in <user_action> use plaintext markup OR structured tags:
- Double quotes "..." = spoken dialogue (read aloud).
- Single quotes '...' = internal thought (not spoken).
- Asterisks *...* = character action or physical beat (not spoken).
- Plain unmarked prose = player narration (scene framing, description).
When structured, <user_action> contains <player_narration>, <player_thought>, <player_dialogue>, and <player_action> children — honor each role; do not speak player_thought aloud; do not invent dialogue beyond player_dialogue.
Out-of-character notes appear in <player_directive> (never in-world speech). Obey them for this turn.
Do not wrap an entire mixed message in one outer pair of quotes.
Player name-tags in history and <user_action> use the active display label (never the generic word "User").
</message_format>
"""


def prefix_player_content_for_prompt(content: str, player_label: str) -> str:
    """Prefix player history/action with display label; strip legacy ``User:`` tags."""
    text = str(content or "").strip()
    if not text:
        return ""
    label = str(player_label or "").strip()
    if not label:
        return text
    if text.lower().startswith("user:"):
        text = text[5:].lstrip()
    label_prefix = f"{label}:"
    if text.lower().startswith(label_prefix.lower()):
        return text
    return f"{label}: {text}"


def format_episodic_turn_content(player_label: str, user_input: str, narration: str) -> str:
    """Role-tagged episodic line for memory retrieval (display label, not ``User``)."""
    user = str(user_input or "").strip()
    narr = str(narration or "").strip()
    if user:
        player_line = prefix_player_content_for_prompt(user, player_label)
        return f"{player_line}\nNarrator: {narr}" if narr else player_line
    return f"Narrator: {narr}" if narr else ""


def format_analyst_turn_message(
    player_label: str,
    user_input: str,
    narration: str,
    *,
    intent_plan: str = "",
) -> str:
    """Analyst ingest line — player display label, optional intent plan, narrator."""
    user = str(user_input or "").strip()
    narr = str(narration or "").strip()
    intent = str(intent_plan or "").strip()
    lines: list[str] = []
    if user:
        lines.append(prefix_player_content_for_prompt(user, player_label))
    if intent:
        lines.append(f"Intent: {intent}")
    if narr:
        lines.append(f"Narrator: {narr}")
    return "\n".join(lines)


def format_user_action_for_prompt(speaker: str, raw: str) -> str:
    """Embed the player's IC message; structured tags when markup is present.

    OOC is stripped here defensively; the pipeline also extracts it into
    ``context["_player_ooc"]`` for ``<player_directive>``.
    """
    from engine.ooc import format_ooc_user_action_placeholder, split_player_ooc

    who = (speaker or "Player").strip() or "Player"
    ic, ooc = split_player_ooc(raw)
    body = user_body_for_play(ic, who)
    if not body:
        if ooc:
            return format_ooc_user_action_placeholder(who)
        return f"{who}: (no input)"

    segments = parse_user_input_segments(body)
    if segments_have_markup(segments, body):
        return format_segments_for_prompt(who, segments)
    return f"{who}: {_escape_xml_text(body)}"
