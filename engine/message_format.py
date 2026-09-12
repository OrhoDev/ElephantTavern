"""Shared RP message conventions for prompts and ingest."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from engine.user_input_segments import (
    _escape_xml_text,
    format_segments_for_prompt,
    parse_user_input_segments,
    segments_have_markup,
    user_body_for_play,
)

MESSAGE_FORMAT_PROMPT_BLOCK = """<message_format>
Player lines in <user_action> use SillyTavern-style plaintext markup OR structured tags:
- Asterisks *...* = action or description (not spoken).
- Double quotes "..." = spoken dialogue (read aloud).
- Quotes inside asterisks *"..."* = internal thought (not spoken).
- Single quotes '...' = internal thought (legacy; same as *"..."*).
- Plain unmarked prose = player narration (scene framing).
When structured, <user_action> contains <player_narration>, <player_thought>, <player_dialogue>, and <player_action> children — honor each role; do not speak player_thought aloud; do not invent dialogue beyond player_dialogue.
Out-of-character notes appear in <player_directive> (never in-world speech). Obey them for this turn.
Do not wrap an entire mixed message in one outer pair of quotes.
Player name-tags in history and <user_action> use the active display label (never the generic word "User").
</message_format>
"""

PROSE_FORMATS = ("asterisk", "novel", "script")
DEFAULT_PROSE_FORMAT = "asterisk"


def normalize_prose_format(raw: Any) -> str:
    v = str(raw or "").strip().lower()
    if v in PROSE_FORMATS:
        return v
    return DEFAULT_PROSE_FORMAT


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


_OPENING_QUOTE_RE = re.compile(
    r'[\u0022\u201c\u00ab]([^"\u201d\u00bb]*)[\u0022\u201d\u00bb]'
)
_WRAPPED_ASTERISK_RE = re.compile(r"\*([^*]+)\*")
_LONE_ASTERISK_LINE_RE = re.compile(r"(?m)^\s*\*\s*$")


def strip_orphan_asterisks(text: str) -> str:
    """Unwrap matched *pairs* and drop leftover orphan asterisks."""
    s = _LONE_ASTERISK_LINE_RE.sub("", str(text or ""))
    s = _WRAPPED_ASTERISK_RE.sub(r"\1", s)
    s = s.replace("*", "")
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def opening_message_to_panels(text: str, speaker: str) -> List[Dict[str, Any]]:
    """Split an ST/Chub first_mes blob into narration and dialogue panels.

    Quoted speech becomes dialogue (quote interior only). Attribution and
    asterisk action stay narration. ``subtype: opening`` is set on the first
    panel only.
    """
    raw = str(text or "").strip()
    if not raw:
        return []
    who = str(speaker or "Character").strip() or "Character"
    panels: List[Dict[str, Any]] = []
    pos = 0
    for match in _OPENING_QUOTE_RE.finditer(raw):
        before = strip_orphan_asterisks(raw[pos:match.start()])
        if before:
            panels.append({"type": "narration", "text": before})
        quote = str(match.group(1) or "").strip()
        if quote:
            panels.append({"type": "dialogue", "speaker": who, "text": quote})
        pos = match.end()
    rest = strip_orphan_asterisks(raw[pos:])
    if rest:
        panels.append({"type": "narration", "text": rest})
    if not panels:
        cleaned = strip_orphan_asterisks(raw)
        if cleaned:
            panels.append({"type": "narration", "text": cleaned})
    if panels:
        panels[0]["subtype"] = "opening"
    return panels

