"""Small text normalizers shared across ingest and studio."""

from __future__ import annotations


def normalize_opening_message(text: str, *, max_len: int = 4200) -> str:
    """Preserve line breaks and dialogue punctuation (including quotes)."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = raw[:max_len]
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
