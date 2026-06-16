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
Do not wrap an entire mixed message in one outer pair of quotes.
</message_format>
"""


def format_user_action_for_prompt(speaker: str, raw: str) -> str:
    """Embed the player's message; structured tags when markup is present."""
    who = (speaker or "You").strip() or "You"
    body = user_body_for_play(raw, who)
    if not body:
        return f"{who}: (no input)"

    segments = parse_user_input_segments(body)
    if segments_have_markup(segments, body):
        return format_segments_for_prompt(who, segments)
    return f"{who}: {_escape_xml_text(body)}"
