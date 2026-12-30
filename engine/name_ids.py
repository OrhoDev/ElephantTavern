"""Names in any alphabet: plain a-z0-9 ids, their words, and how long text is.

An id is a folder or file name, a key and part of a URL, so it stays plain. Names with
letters that have no plain form get a short fingerprint. Without it every such name
ended up as the same id, or as none. The browser has the same rule in
``frontend/src/utils/nameId.js``: both sides must give one name one id.
"""

from __future__ import annotations

import re
import unicodedata


def fingerprint(name: object) -> str:
    """Eight hex digits when a plain id would lose letters of this name, else ''."""
    text = unicodedata.normalize("NFC", str(name or "").strip().lower())
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    letters = [ch for ch in plain if ch.isalnum()]
    if not text or (letters and all(ord(ch) < 128 for ch in letters)):
        return ""
    value = 0x811C9DC5  # FNV-1a, 32 bit
    for byte in text.encode("utf-8"):
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return f"{value:08x}"


def name_words(name: object) -> list[str]:
    """The whole words of a name, lowercase, in any alphabet."""
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", str(name or "").casefold()))


def shown_length(text: object) -> int:
    """How long text is to read. A Japanese or Chinese sign says about what two letters do."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in str(text or ""))


def plain_id(name: object, *, sep: str = "_", limit: int = 64, word: str = "") -> str:
    """``Ash Guild`` gives ``ash_guild``, ``Город 17`` gives ``17_`` and its fingerprint.

    ``word`` stands in where no plain letter is left. ``Zoë`` keeps the id it always had.
    """
    text = str(name or "").strip().lower()
    base = re.sub(r"[^a-z0-9]+", sep, text).strip(sep)
    mark = fingerprint(text)
    if not mark:
        return (base or word)[:limit]
    return sep.join(part for part in ((base or word)[: limit - 9].strip(sep), mark) if part)
