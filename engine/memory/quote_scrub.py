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


def _question_words(query: str) -> set[str]:
    from engine.memory.retrieval_bm25 import _FTS_STOPWORDS, _sanitize_fts_query

    return {w for w in _sanitize_fts_query(str(query or "")).split() if w not in _FTS_STOPWORDS}


def _hits(sentence: str, words: set[str]) -> set[str]:
    """Question words in the sentence; ``leave`` also finds ``leaves``."""
    said = re.findall(r"\w+", sentence.lower())
    return {w for w in words if any(s.startswith(w) or (len(s) > 3 and w.startswith(s)) for s in said)}


def excerpt_for_question(text: str, query: str, cap: int) -> str:
    """The stretch of about ``cap`` characters that answers the question.

    A long turn cut at the front would lose whatever happened at its end, even when
    that is the reason it was found.
    """
    if len(text) <= cap:
        return text
    words = _question_words(query)
    parts = _sentences(text)
    scores = [len(_hits(part, words)) for part in parts]
    if not any(scores):
        return text
    lo = hi = scores.index(max(scores))
    room = cap - len(parts[lo]) - 2
    # Grow outwards, what followed first: an answer often comes after its cue.
    while True:
        if hi + 1 < len(parts) and len(parts[hi + 1]) < room:
            hi += 1
            room -= len(parts[hi]) + 1
        elif lo > 0 and len(parts[lo - 1]) < room:
            lo -= 1
            room -= len(parts[lo]) + 1
        else:
            break
    return ("… " if lo else "") + "\n".join(parts[lo:hi + 1])


def scrub_retrieved_quote(content: str, context: Optional[dict], query: str = "") -> str:
    """Drop sentences that assert a place, bond, or time the ledger does not hold.

    A sentence the player is asking about stays: "the barge leaves on Thursday" is the
    answer to "when does the barge leave", not a claim about today.
    """
    from engine.message_format import without_ledger_block

    text = without_ledger_block(content).strip()
    if not text:
        return ""
    ctx = context if isinstance(context, dict) else {}
    bonds = _ledger_bonds(ctx)
    weekday = _committed_weekday(ctx)
    frozen = weekday is None
    scene = str(ctx.get("scene") or "").strip()
    words = _question_words(query)
    kept: list[str] = []
    for sentence in _sentences(text):
        asked = bool(words) and len(_hits(sentence, words)) >= min(2, len(words))
        if not asked and _drops_sentence(sentence, ctx, bonds=bonds, weekday=weekday, frozen=frozen, scene=scene):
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
    """A memory sentence is not dropped for naming a place."""
    del sentence, context, scene
    return False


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
