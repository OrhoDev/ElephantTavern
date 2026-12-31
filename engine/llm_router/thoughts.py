"""Take a model's written-out thoughts off its answer.

Some models on the player's own machine think inside the reply, as ``<think>…</think>``.
Some servers send only the closing tag, because the prompt already opened it.
"""

from __future__ import annotations

import re

_NAMES = "think|thinking|reasoning"
_OPEN = re.compile(rf"\s*<\s*(?:{_NAMES})\s*>", re.IGNORECASE)
_CLOSE = re.compile(rf"<\s*/\s*(?:{_NAMES})\s*>", re.IGNORECASE)


def without_thoughts(text: str) -> str:
    """The answer alone. Empty when the model never got past thinking."""
    raw = str(text or "")
    closed = _CLOSE.search(raw)
    if closed:
        return raw[closed.end() :].lstrip()
    return "" if _OPEN.match(raw) else raw
