"""Shared RP message conventions for prompts and ingest."""

from __future__ import annotations

MESSAGE_FORMAT_PROMPT_BLOCK = """<message_format>
Player lines in <user_action> and NPC lines in <narration> may use RP markup:
- Double quotes "..." = spoken dialogue (read aloud).
- *Asterisk prose* = action, gesture, description, or anything that is not spoken dialogue.
- Plain unmarked text = narration or scene description.
- Do not wrap an entire mixed message in one outer pair of quotes.
- No required order — mix quotes and asterisk prose however fits the beat.
</message_format>
"""


def format_user_action_for_prompt(speaker: str, raw: str) -> str:
    """Embed the player's raw message without forcing outer quotation marks."""
    who = (speaker or "You").strip() or "You"
    body = str(raw or "").strip()
    if not body:
        return f"{who}: (no input)"
    return f"{who}: {body}"
