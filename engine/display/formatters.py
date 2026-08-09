"""Display-layer formatters — never used in prompt assembly or persisted history."""

from __future__ import annotations

import re


def display_only_second_person(text: str) -> str:
    """For UI display only. Never written to history or used in prompts."""
    quotes: list[str] = []

    def _mask(m: re.Match[str]) -> str:
        quotes.append(m.group(0))
        return f"__Q{len(quotes) - 1}__"

    masked = re.sub(r'"[^"]*"', _mask, str(text or ""))
    masked = re.sub(r"\bI'm\b", "You're", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bI was\b", "You were", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bI am\b", "You are", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bI've\b", "You've", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bI'll\b", "You'll", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bI'd\b", "You'd", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bmyself\b", "yourself", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bmine\b", "yours", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bmy\b", "your", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bme\b", "you", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bI\b", "You", masked)

    for i, q in enumerate(quotes):
        masked = masked.replace(f"__Q{i}__", q)
    return masked
