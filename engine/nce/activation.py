"""
ST-style activation gate. Decides which entries are eligible for ranking
*before* BM25 runs. Constants always pass; non-constants need a key hit on
the scan buffer; inclusion-group conflicts resolve by insertion order.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Tuple

from engine.nce._models import LoreEntry


def build_scan_buffer(
    history: List[str] | None,
    scan_depth: int,
    scene: str = "",
    extras: Iterable[str] | None = None,
) -> str:
    """
    Compose a single lowercase string for keyword matching.

    `history` is the alternating user/narrator log (same shape used by the
    narrator prompt). We take the last `scan_depth` lines so that single-message
    queries don't drown out repeated scene cues.
    """
    parts: List[str] = []
    if isinstance(history, list) and history:
        from engine.turn_history import history_entry_content

        tail = history[-max(int(scan_depth), 0):]
        start = len(history) - len(tail)
        parts.extend(
            history_entry_content(row, index=start + offset)
            for offset, row in enumerate(tail)
            if history_entry_content(row, index=start + offset)
        )
    if scene:
        parts.append(scene)
    if extras:
        parts.extend([e for e in extras if e])
    return "\n".join(p for p in parts if p).lower()


def _key_hits(key: str, scan_buffer_lower: str, whole_word: bool) -> bool:
    if not key:
        return False
    needle = key.lower()
    if not whole_word:
        return needle in scan_buffer_lower
    esc = re.escape(needle)
    return re.search(rf"(?<!\w){esc}(?!\w)", scan_buffer_lower) is not None


def activate(
    entries: List[LoreEntry],
    scan_buffer_lower: str,
    whole_word: bool = False,
) -> Tuple[List[LoreEntry], List[LoreEntry]]:
    """
    Returns (constants, keyword_hits). Constants are always candidates;
    keyword_hits only includes entries with a positive primary-key match.
    """
    constants: List[LoreEntry] = []
    keyword_hits: List[LoreEntry] = []
    for e in entries:
        if not e.enabled:
            continue
        if e.constant:
            constants.append(e)
            continue
        if not e.keys:
            # No keys + not constant = unreachable; skip.
            continue
        for k in e.keys:
            if _key_hits(k, scan_buffer_lower, whole_word):
                keyword_hits.append(e)
                break
    return constants, keyword_hits


def resolve_inclusion_groups(entries: List[LoreEntry]) -> List[LoreEntry]:
    """
    For each non-empty `group` keep only the entry with the highest
    `insertion_order` (ties broken by stable id sort). Entries with empty
    group strings pass through untouched.
    """
    by_group: Dict[str, List[LoreEntry]] = {}
    free: List[LoreEntry] = []
    for e in entries:
        g = (e.group or "").strip()
        if not g:
            free.append(e)
        else:
            by_group.setdefault(g, []).append(e)

    winners: List[LoreEntry] = list(free)
    for g, members in by_group.items():
        members.sort(key=lambda x: (-int(x.insertion_order), x.id))
        winners.append(members[0])
    return winners
