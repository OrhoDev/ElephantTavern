"""Keyword search for scripts whose words are not set apart by spaces.

The FTS5 index holds a whole Japanese sentence as one word, so no question ever hits it.
Here a scene matches by the pairs of characters it shares with the question. Rare pairs
count more. Nothing is stored for it, so it works on every existing story.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Set

# Thai, Lao, Burmese, Khmer, Japanese, Chinese; Korean too, where endings stick to the word.
_RUN = re.compile(
    "[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3005-\u3007\u3040-\u30ff"
    "\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]+"
)
_HAN = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_KANA_ONLY = re.compile("^[\u3040-\u309f]+$")
_EXCERPT = 360


def is_unspaced(text: Any) -> bool:
    return bool(_RUN.search(str(text or "")))


def search_terms(query: str, words: Iterable[str] = ()) -> Dict[str, float]:
    """Pairs of characters to look for, with a weight, plus the ordinary ``words`` of the question."""
    terms: Dict[str, float] = {w: 1.0 for w in words if w and not is_unspaced(w)}
    for run in _RUN.findall(str(query or "")):
        for i in range(max(1, len(run) - 1)):
            pair = run[i : i + 2]
            # Endings and particles are in every sentence.
            terms[pair] = 0.2 if _KANA_ONLY.match(pair) else 1.0
        for char in _HAN.findall(run):
            terms.setdefault(char, 0.5)
    return terms


def _excerpt(text: str, best: str) -> str:
    if len(text) <= _EXCERPT:
        return text
    start = max(0, text.lower().find(best) - _EXCERPT // 3)
    end = min(len(text), start + _EXCERPT)
    return ("..." if start else "") + text[start:end].strip() + ("..." if end < len(text) else "")


def rank_unspaced(
    rows: Iterable[dict],
    terms: Dict[str, float],
    *,
    limit: int,
    current_turn: Optional[int],
    decay_rate: float,
    any_word: bool = False,
) -> List[dict]:
    """Best rows first, with ``rank`` below zero as in FTS5 and the same fading of old turns."""
    found: List[tuple[dict, Set[str]]] = []
    seen_in: Dict[str, int] = {}
    total = 0
    for row in rows:
        total += 1
        text = str(row.get("content") or "").lower()
        hits = {t for t in terms if t in text}
        for term in hits:
            seen_in[term] = seen_in.get(term, 0) + 1
        if hits:
            found.append((dict(row), hits))
    # Shared endings alone say nothing about what a scene is about.
    telling = {t for t, weight in terms.items() if weight >= 0.5}
    needed = min(0.5 if any_word else 1.0, sum(terms[t] for t in telling))
    out: List[tuple[float, dict]] = []
    for row, hits in found:
        if not hits & telling or sum(terms[t] for t in hits & telling) < needed:
            continue
        worth = {t: terms[t] * math.log(1.0 + total / seen_in[t]) for t in hits}
        text = str(row.get("content") or "")
        # A long scene shares more pairs with anything.
        row["rank"] = -sum(worth.values()) / (1.0 + math.log1p(len(text)) / 10.0)
        row["content"] = _excerpt(text, max(worth, key=lambda t: worth[t]))
        order = row["rank"]
        if current_turn is not None and str(row.get("memory_tier") or "episodic") != "core":
            order /= 1.0 + decay_rate * max(0, int(current_turn) - int(row.get("turn_number") or 0))
        out.append((order, row))
    out.sort(key=lambda pair: pair[0])
    return [row for _order, row in out[: max(0, int(limit))]]
