"""Small models write ``[Ren Carver] Hello.`` or ``[Present]Ren`` where the format asks for angle tags.

Only the format's own words and the names of people who may speak are read this way.
Any other square bracket is the story's text and stays.
"""

from __future__ import annotations

import re
from typing import List, Optional

_LEDGER_IN_BRACKETS_RE = re.compile(
    r"\[\s*(<\s*ledger\b[^>]*>.*?</\s*ledger\s*>)\s*\]", re.IGNORECASE | re.DOTALL
)
_LEDGER_WORD_RE = re.compile(r"(?im)^[ \t]*\[\s*(/?)\s*ledger\s*\][ \t]*$")
_BLOCK_RE = re.compile(
    r"(?im)^[ \t]*\[\s*(present|scene_update)\s*\][ \t]*:?[ \t]*([^\[\]<>\n]*?)[ \t]*"
    r"(?:\[\s*/[^\]\n]*\]|</[^>\n]*>)?[ \t]*$"
)
_HEADING_RE = re.compile(r"\A\s*#{1,6}[ \t]+([^\n]+?)[ \t]*#*[ \t]*(?:\n+|\Z)")


def angle_block_tags(text: str) -> str:
    """``[Present]Ren Carver`` → ``<present>Ren Carver</present>``. An empty one says nothing and goes."""
    out = _LEDGER_IN_BRACKETS_RE.sub(r"\1", str(text or ""))
    out = _LEDGER_WORD_RE.sub(lambda m: f"<{m.group(1)}ledger>", out)

    def _block(match: re.Match[str]) -> str:
        tag, body = match.group(1).lower(), match.group(2).strip()
        return f"<{tag}>{body}</{tag}>" if body else ""

    return _BLOCK_RE.sub(_block, out)


def angle_speaker_tags(text: str, roster: Optional[List[dict]]) -> str:
    """``[Ren Carver] Hello.`` at the start of a line → ``<Ren Carver>Hello.</>``."""
    from engine.narration_panels.tagged_prose import _roster_tag_aliases

    out = str(text or "")
    names = _roster_tag_aliases(list(roster or []))
    if "[" not in out or not names:
        return out
    line_re = re.compile(
        r"(?im)^[ \t]*\[\s*(" + "|".join(re.escape(n) for n in names) + r")\s*\][ \t]*:?[ \t]*"
        r"([^\n]*?)[ \t]*(?:\[\s*/[^\]\n]*\]|</[^>\n]*>)?[ \t]*$"
    )

    def _line(match: re.Match[str]) -> str:
        name, words = match.group(1), match.group(2)
        if not words:
            return ""
        return words if name.lower() == "narrator" else f"<{name}>{words}</>"

    return line_re.sub(_line, out)


def drop_place_heading(text: str, context: Optional[dict]) -> str:
    """Drop ``# Caldera Rim`` above the reply. A heading that is not the world or a place stays."""
    raw = str(text or "")
    match = _HEADING_RE.match(raw)
    if not match:
        return raw
    from engine.location.travel import _authored_catalog_names
    from engine.style_steering import world_name_from_context

    known = [world_name_from_context(context), *_authored_catalog_names(context)]
    plain = {re.sub(r"[\W_]+", " ", str(name or "")).strip().casefold() for name in known} - {""}
    title = re.sub(r"[\W_]+", " ", match.group(1)).strip().casefold()
    return raw[match.end():] if title in plain else raw
