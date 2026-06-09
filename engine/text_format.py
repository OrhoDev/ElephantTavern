"""Small text normalizers shared across ingest and studio."""

from __future__ import annotations


def strip_outer_wrapping_quotes(text: str) -> str:
    """Remove one pair of quotes only when they wrap the entire string."""
    t = str(text or "").strip()
    if len(t) < 2:
        return t

    pairs = (('"', '"'), ("\u201c", "\u201d"), ("\u2018", "\u2019"))
    for lo, hi in pairs:
        if t.startswith(lo) and t.endswith(hi):
            return t[len(lo) : -len(hi)]

    if t.startswith("'") and t.endswith("'") and t.count("'") == 2:
        return t[1:-1]

    return t


def normalize_opening_message(text: str, *, max_len: int = 4200) -> str:
    """Preserve line breaks; strip accidental whole-string quote wrappers."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = raw[:max_len]
    raw = strip_outer_wrapping_quotes(raw)
    lines: list[str] = []
    for ln in raw.splitlines():
        stripped = ln.rstrip()
        if not stripped.strip():
            lines.append(stripped)
            continue
        chars = list(stripped)
        for i, ch in enumerate(chars):
            if ch.isalpha():
                chars[i] = ch.upper()
                break
        lines.append("".join(chars))
    return "\n".join(lines)
