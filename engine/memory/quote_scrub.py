"""Prompt-only scrub of retrieved quotes that re-litigate the ledger.

The stored episodic row stays. Recent ``<history>`` stays. This runs on the
``<memory_context>`` snippet only.
"""

from __future__ import annotations

import re
from typing import Optional

_WEEKDAY_RE = re.compile(
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.IGNORECASE,
)
_CLOCK_RE = re.compile(
    r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\b(?:1[0-2]|0?[1-9])\s*(?:a\.?m\.?|p\.?m\.?)\b",
    re.IGNORECASE,
)
_DATING_RE = re.compile(
    r"\b(?:dating|girlfriend|boyfriend)\b|"
    r"\b(?:we(?:'re| are)|they(?:'re| are))\s+(?:a\s+)?couple\b",
    re.IGNORECASE,
)
_FRIEND_RE = re.compile(
    r"\b(?:we(?:'re| are)|they(?:'re| are)|became|are now)\s+friends\b|"
    r"\b(?:best friends|is my friend|are friends)\b",
    re.IGNORECASE,
)
_ENEMY_RE = re.compile(
    r"\b(?:enemies|is my enemy|are enemies|sworn enemy)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def scrub_retrieved_quote(content: str, context: Optional[dict]) -> str:
    """Drop sentences that assert a place, bond, or time the ledger does not hold."""
    text = str(content or "").strip()
    if not text:
        return ""
    ctx = context if isinstance(context, dict) else {}
    bonds = _ledger_bonds(ctx)
    weekday = _committed_weekday(ctx)
    frozen = weekday is None
    scene = str(ctx.get("scene") or "").strip()
    kept: list[str] = []
    for sentence in _sentences(text):
        if _drops_sentence(sentence, ctx, bonds=bonds, weekday=weekday, frozen=frozen, scene=scene):
            continue
        kept.append(sentence.strip())
    return "\n".join(part for part in kept if part).strip()


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]


def _drops_sentence(
    sentence: str,
    context: dict,
    *,
    bonds: set[str],
    weekday: Optional[str],
    frozen: bool,
    scene: str,
) -> bool:
    if _schedule_conflicts(sentence, frozen=frozen, weekday=weekday):
        return True
    if _bond_conflicts(sentence, bonds):
        return True
    return _arrival_conflicts(sentence, context, scene)


def _schedule_conflicts(sentence: str, *, frozen: bool, weekday: Optional[str]) -> bool:
    named = {m.group(1).lower() for m in _WEEKDAY_RE.finditer(sentence)}
    has_clock = bool(_CLOCK_RE.search(sentence))
    if frozen:
        return bool(named or has_clock)
    if not named:
        return False
    return any(day != weekday for day in named)


def _bond_conflicts(sentence: str, bonds: set[str]) -> bool:
    if _DATING_RE.search(sentence) and "dating" not in bonds:
        return True
    if _FRIEND_RE.search(sentence) and "friend" not in bonds:
        return True
    if _ENEMY_RE.search(sentence) and "enemy" not in bonds:
        return True
    return False


def _arrival_conflicts(sentence: str, context: dict, scene: str) -> bool:
    try:
        from engine.location.travel import extract_explicit_location_label, same_location_label
    except Exception:
        return False
    label = extract_explicit_location_label(sentence, context)
    if not label:
        return False
    if scene and same_location_label(label, scene):
        return False
    return True


def _committed_weekday(context: dict) -> Optional[str]:
    ch = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
    if _chrono_frozen(ch):
        return None
    try:
        from engine.chrono.display import _DOW_NAMES

        day = max(1, int(ch.get("day", 1) or 1))
        start = int(ch.get("start_weekday", 0) or 0) % 7
        return _DOW_NAMES[(start + day - 1) % 7].lower()
    except Exception:
        return None


def _chrono_frozen(ch: dict) -> bool:
    if not ch or ch.get("enabled", False) is False:
        return True
    if "minutes_per_turn" not in ch:
        return False
    try:
        return int(ch.get("minutes_per_turn") or 0) <= 0
    except (TypeError, ValueError):
        return True


def _ledger_bonds(context: dict) -> set[str]:
    sid = context.get("memory_session_id")
    if sid is None or not str(sid).strip():
        return set()
    try:
        from engine.memory.attributes import get_active_relations

        rows = get_active_relations(sid, context) or []
    except Exception:
        return set()
    kinds: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        pred = str(row.get("predicate") or "").lower()
        if any(token in pred for token in ("dating", "girlfriend", "boyfriend", "couple")):
            kinds.add("dating")
        if "friend" in pred:
            kinds.add("friend")
        if "enem" in pred:
            kinds.add("enemy")
    return kinds
