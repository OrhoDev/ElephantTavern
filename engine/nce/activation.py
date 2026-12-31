"""
ST-style activation gate. Decides which entries are eligible for ranking
*before* BM25 runs. Constants always pass; non-constants need a key hit on
the scan buffer; inclusion-group conflicts resolve by insertion order.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from engine.memory.retrieval_unspaced import is_unspaced
from engine.nce.models import LoreEntry

_LOREBOOK_PREFIX = "lorebook:"


def scan_parts(
    history: List[str] | None,
    scan_depth: int,
    scene: str = "",
    extras: Iterable[str] | None = None,
) -> List[str]:
    """The texts to look for keywords in, oldest first.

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
    return [p for p in parts if p]


def build_scan_buffer(
    history: List[str] | None,
    scan_depth: int,
    scene: str = "",
    extras: Iterable[str] | None = None,
) -> str:
    """Compose a single lowercase string for keyword matching."""
    return "\n".join(scan_parts(history, scan_depth, scene=scene, extras=extras)).lower()


def _key_hits(key: str, scan_buffer_lower: str, whole_word: bool) -> bool:
    if not key:
        return False
    needle = key.lower()
    esc = re.escape(needle)
    if not whole_word:
        if len(needle) > 3 or is_unspaced(needle):
            return needle in scan_buffer_lower
        # "Bo" is in "about" and "ash" is in "washed".
        return re.search(rf"(?<!\w){esc}(?:e?s)?(?!\w)", scan_buffer_lower) is not None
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


def lorebook_owner(source: str) -> Optional[str]:
    """Character key for a bound book. World entries return None."""
    src = str(source or "").strip()
    if not src.lower().startswith(_LOREBOOK_PREFIX):
        return None
    owner = src.split(":", 1)[1].strip().lower()
    return owner or None


def present_lore_keys(characters: Sequence[dict] | None) -> List[str]:
    """Ids a live roster row can own a lorebook under."""
    from engine.authoring import slugify

    out: List[str] = []
    seen: set[str] = set()
    for char in characters or []:
        if not isinstance(char, dict):
            continue
        bits = [
            str(char.get("character_id") or "").strip(),
            str(char.get("char_key") or "").strip(),
            slugify(str(char.get("name") or "")),
        ]
        for bit in bits:
            key = bit.lower()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(key)
    return out


def filter_lorebook_entries(
    entries: List[LoreEntry],
    *,
    present_ids: Iterable[str],
    mention_text: str,
    whole_word: bool = False,
) -> Tuple[List[LoreEntry], List[str]]:
    """Keep world lore. A character book stays only for its owner, or a user-line key.

    Standing next to someone else does not make their book eligible. Naming a
    key in the player line still can — that person is being talked about.
    """
    present = {str(x).strip().lower() for x in (present_ids or []) if str(x).strip()}
    mention = str(mention_text or "").lower()
    kept: List[LoreEntry] = []
    dropped: List[str] = []
    for entry in entries:
        owner = lorebook_owner(getattr(entry, "source", ""))
        if owner is None or owner in present:
            kept.append(entry)
            continue
        if any(_key_hits(key, mention, whole_word) for key in (entry.keys or [])):
            kept.append(entry)
            continue
        dropped.append(entry.id)
    return kept, dropped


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
