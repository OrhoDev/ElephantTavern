"""Out-of-character player directives (OOC) and the standing session author's note.

Extracted from the player line, injected as <player_directive> for the narrator /
intent models, and kept out of in-character history / memory ingest.
"""

from __future__ import annotations

import re
from typing import Tuple

# (OOC: …) / (ooc:…) — no nested parentheses
_PAREN_OOC_RE = re.compile(
    r"\(\s*ooc\s*:\s*([^)]+?)\)",
    re.IGNORECASE | re.DOTALL,
)

# [[ooc: …]] / [[OOC:…]]
_BRACKET_OOC_RE = re.compile(
    r"\[\[\s*ooc\s*:\s*(.+?)\]\]",
    re.IGNORECASE | re.DOTALL,
)

_SLASH_LINE_RE = re.compile(r"^\s*/ooc(?:\s+(.*))?$", re.IGNORECASE)
_SLASH_INLINE_RE = re.compile(r"^(.*?)\s+/ooc(?:\s+(.*))?$", re.IGNORECASE)
_SLASH_ONLY_RE = re.compile(r"^/ooc(?:\s+(.*))?$", re.IGNORECASE)


def is_ooc_slash_command(raw: str) -> bool:
    """True when the message begins with the /ooc slash form."""
    t = str(raw or "").strip()
    if not t:
        return False
    first = t.split(None, 1)[0].lower()
    return first == "/ooc"


def split_player_ooc(raw: str) -> Tuple[str, str]:
    """Split player text into (in_character, ooc_directive).

    Supported forms (can combine; OOC chunks are joined):
    - ``(OOC: ignore Ramona this turn)``
    - ``[[ooc: keep the fight off-screen]]``
    - ``/ooc ignore Ramona`` (alone, trailing line, or after IC on same line)
    """
    text = str(raw or "")
    if not text.strip():
        return "", ""

    chunks: list[str] = []

    def _collect(match: re.Match) -> str:
        note = str(match.group(1) or "").strip()
        if note:
            chunks.append(note)
        return " "

    text = _PAREN_OOC_RE.sub(_collect, text)
    text = _BRACKET_OOC_RE.sub(_collect, text)

    stripped = text.strip()
    # Only a single-line message can be OOC-only; when more lines follow the
    # directive they are in-character and must survive the split.
    only = _SLASH_ONLY_RE.match(stripped) if "\n" not in stripped else None
    if only:
        note = str(only.group(1) or "").strip()
        if note:
            chunks.append(note)
        ooc = " ".join(chunks).strip()
        return "", ooc

    kept_lines: list[str] = []
    for line in text.split("\n"):
        m_line = _SLASH_LINE_RE.match(line)
        if m_line:
            note = str(m_line.group(1) or "").strip()
            if note:
                chunks.append(note)
            continue
        m_inline = _SLASH_INLINE_RE.match(line)
        if m_inline and str(m_inline.group(1) or "").strip():
            kept_lines.append(str(m_inline.group(1)).rstrip())
            note = str(m_inline.group(2) or "").strip()
            if note:
                chunks.append(note)
            continue
        kept_lines.append(line)

    ic = "\n".join(kept_lines)
    ic = re.sub(r"[ \t]+\n", "\n", ic)
    ic = re.sub(r"\n{3,}", "\n\n", ic)
    ic = re.sub(r"[ \t]{2,}", " ", ic).strip()
    ooc = " ".join(chunks).strip()
    return ic, ooc


def format_ooc_user_action_placeholder(speaker: str) -> str:
    who = (speaker or "Player").strip() or "Player"
    return f"{who}: (no in-character action — obey <player_directive>)"


AUTHOR_NOTE_MAX_CHARS = 2000


def normalize_author_note(raw: str) -> str:
    """Collapse a standing session note. Empty means no note."""
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    return text[:AUTHOR_NOTE_MAX_CHARS]


def author_note_from_context(context) -> str:
    if not isinstance(context, dict):
        return ""
    prefs = context.get("session_prefs")
    if not isinstance(prefs, dict):
        return ""
    return normalize_author_note(prefs.get("author_note"))


def author_note_prompt_block(context) -> str:
    """Standing session instruction. A same-turn player_directive still wins."""
    note = author_note_from_context(context)
    if not note:
        return ""
    from engine.user_input_segments import _escape_xml_text

    return (
        "<author_note>\n"
        "Standing instruction for this session. It is not spoken in-world. "
        "Follow it on every turn. A <player_directive> on this turn overrides it where they conflict.\n"
        f"{_escape_xml_text(note)}\n"
        "</author_note>\n"
    )
