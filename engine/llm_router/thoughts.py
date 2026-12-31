"""Take a model's written-out thoughts off its answer.

Some models on the player's own machine think inside the reply, as ``<think>…</think>``.
Some servers send only the closing tag, because the prompt already opened it.
"""

from __future__ import annotations

import re

_NAMES = "think|thinking|reasoning"
_OPEN = re.compile(rf"\s*<\s*(?:{_NAMES})\s*>", re.IGNORECASE)
_CLOSE = re.compile(rf"<\s*/\s*(?:{_NAMES})\s*>", re.IGNORECASE)
_TAGS = tuple(f"<{slash}{name}>" for slash in ("", "/") for name in _NAMES.split("|"))


def without_thoughts(text: str) -> str:
    """The answer alone. Empty when the model never got past thinking."""
    raw = str(text or "")
    closed = _CLOSE.search(raw)
    if closed:
        return raw[closed.end() :].lstrip()
    return "" if _OPEN.match(raw) else raw


class ThoughtFilter:
    """The same for a reply that arrives in pieces."""

    def __init__(self) -> None:
        self._held = ""
        self._thinking = False
        self._answering = False  # the thoughts are over
        self._begun = False  # and the answer has its first letter
        self._sent = False

    def feed(self, piece: str) -> tuple[bool, str]:
        """``(restart, text)``. ``restart`` means the text sent so far was thought, not story."""
        text = self._held + piece
        self._held = ""
        if self._answering:
            return False, self._answer(text)
        closed = _CLOSE.search(text)
        if closed:
            restart, self._thinking, self._answering, self._sent = self._sent, False, True, True
            return restart, self._answer(text[closed.end() :])
        if not self._thinking and not self._sent and _OPEN.match(text):
            self._thinking = True
        start = text.rfind("<")
        tail = re.sub(r"\s", "", text[start:]).lower() if start >= 0 else ""
        if tail and any(tag.startswith(tail) for tag in _TAGS):
            self._held, text = text[start:], text[:start]
        if self._thinking:
            return False, ""
        self._sent = self._sent or bool(text.strip())
        return False, text

    def _answer(self, text: str) -> str:
        """The blank line after the thoughts is no part of the story."""
        text = text if self._begun else text.lstrip()
        self._begun = self._begun or bool(text)
        return text

    def rest(self) -> str:
        """What was held back in case it became a tag."""
        held, self._held = self._held, ""
        return "" if self._thinking else held
