"""Shared RP message conventions for prompts and ingest."""

from __future__ import annotations

MESSAGE_FORMAT_PROMPT_BLOCK = """<message_format>
Player lines in <user_action> and story in <narration> use simple plaintext markup:
- Double quotes "..." = spoken dialogue (read aloud).
- Plain unmarked prose = actions, gestures, description, and narration.
- Do NOT wrap actions or stage directions in *asterisks* or **double asterisks**.
- Asterisks are reserved for optional UI emphasis only; the model should not emit them for actions.
- Do not wrap an entire mixed message in one outer pair of quotes.
- Mix dialogue and plain prose naturally - no special action markup required.
</message_format>
"""


def format_user_action_for_prompt(speaker: str, raw: str) -> str:
    """Embed the player's raw message without forcing outer quotation marks."""
    who = (speaker or "You").strip() or "You"
    body = str(raw or "").strip()
    if not body:
        return f"{who}: (no input)"
    return f"{who}: {body}"
