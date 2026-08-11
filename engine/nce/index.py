"""
In-memory SQLite FTS5 index over lore entries and chunks.

We keep one isolated `:memory:` DB per `NceEngine` instance to avoid touching
the main `engine.db` schema and to keep recompilation cheap.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from typing import Iterable, List, Tuple

from engine.nce._models import LoreChunk, LoreEntry

_RESERVED = {"and", "or", "not", "near"}
# Common stop-words that turn into noise when OR-joined; trimmed list.
_STOP = {
    "the", "and", "for", "but", "with", "from", "this", "that", "these", "those",
    "into", "onto", "your", "you", "are", "was", "were", "have", "has", "had",
    "they", "them", "their", "his", "her", "she", "him", "its", "out", "off",
    "any", "all", "not", "now", "then", "than", "what", "when", "where", "who",
    "why", "how", "say", "said", "says", "get", "got", "let", "lets", "still",
    "just", "very", "much", "more", "less", "some", "many", "few",
}


def sanitize_query(raw: str) -> str:
    """
    Build an OR-joined FTS5 MATCH expression. The compact lore index would
    almost never satisfy an implicit AND across an entire sentence, so we
    force OR semantics and drop common stop-words.
    """
    if not raw:
        return ""
    cleaned = re.sub(r"[^\w\s]", " ", raw.lower())
    tokens: list[str] = []
    seen: set[str] = set()
    for t in cleaned.split():
        if t in _RESERVED or t in _STOP or len(t) < 3:
            continue
        if t in seen:
            continue
        seen.add(t)
        tokens.append(t)
    if not tokens:
        return ""
    # Cap to keep parser cost bounded on huge buffers.
    tokens = tokens[:64]
    return " OR ".join(tokens)


class FtsIndex:
    """Builds + queries two FTS5 virtual tables (entries and chunks) in memory."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.execute("""
            CREATE VIRTUAL TABLE entries_fts USING fts5(
                entry_id UNINDEXED,
                title,
                keywords,
                head,
                tokenize='porter unicode61'
            )
        """)
        self.conn.execute("""
            CREATE VIRTUAL TABLE chunks_fts USING fts5(
                chunk_id UNINDEXED,
                entry_id UNINDEXED,
                text,
                tokenize='porter unicode61'
            )
        """)

    def populate(self, entries: Iterable[LoreEntry], chunks: Iterable[LoreChunk]) -> None:
        with self._lock:
            cur = self.conn.cursor()
            for e in entries:
                head = (e.content or "")[:240]
                cur.execute(
                    "INSERT INTO entries_fts (entry_id, title, keywords, head) VALUES (?, ?, ?, ?)",
                    (e.id, e.title or "", " ".join(e.keys or []), head),
                )
            for c in chunks:
                cur.execute(
                    "INSERT INTO chunks_fts (chunk_id, entry_id, text) VALUES (?, ?, ?)",
                    (c.chunk_id, c.parent_entry_id, c.text),
                )
            self.conn.commit()

    # ---------------------------------------------------------------- queries

    def query_entries(self, query: str, limit: int = 12) -> List[Tuple[str, float]]:
        """Return [(entry_id, positive_bm25_score)] ranked best-first."""
        sanitized = sanitize_query(query)
        if not sanitized:
            return []
        try:
            with self._lock:
                rows = self.conn.execute(
                    """
                    SELECT entry_id, bm25(entries_fts) AS rank
                    FROM entries_fts
                    WHERE entries_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (sanitized, limit),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [(eid, _bm25_to_positive(rank)) for eid, rank in rows]

    def query_chunks_in_entries(
        self,
        query: str,
        entry_ids: List[str],
        per_entry_limit: int = 2,
    ) -> List[Tuple[str, str, float]]:
        """
        For each entry_id pull top `per_entry_limit` chunks. Returns
        [(chunk_id, entry_id, positive_bm25_score)].

        Single batched FTS MATCH + ``entry_id IN (...)``, then per-entry
        top-k kept in Python (avoids N round-trips).
        """
        if not entry_ids:
            return []
        sanitized = sanitize_query(query)
        if not sanitized:
            return []

        # Preserve call order for stable fallbacks; de-dupe for SQL IN.
        unique_ids: List[str] = []
        seen: set[str] = set()
        for eid in entry_ids:
            if eid in seen:
                continue
            seen.add(eid)
            unique_ids.append(eid)

        per_entry_limit = max(1, int(per_entry_limit))
        placeholders = ",".join("?" for _ in unique_ids)
        try:
            with self._lock:
                rows = self.conn.execute(
                    f"""
                    SELECT chunk_id, entry_id, bm25(chunks_fts) AS rank
                    FROM chunks_fts
                    WHERE chunks_fts MATCH ?
                      AND entry_id IN ({placeholders})
                    ORDER BY rank
                    """,
                    (sanitized, *unique_ids),
                ).fetchall()
        except sqlite3.OperationalError:
            return []

        counts: dict[str, int] = {}
        out: List[Tuple[str, str, float]] = []
        for cid, e_id, rank in rows:
            n = counts.get(e_id, 0)
            if n >= per_entry_limit:
                continue
            counts[e_id] = n + 1
            out.append((cid, e_id, _bm25_to_positive(rank)))
        return out

    def close(self) -> None:
        try:
            with self._lock:
                self.conn.close()
        except Exception:
            pass


def _bm25_to_positive(rank: float | None) -> float:
    """SQLite's bm25() returns negative-ish ranks (lower=better). Flip to positive
    so callers can compare with intuitive 'higher = better' ordering."""
    if rank is None:
        return 0.0
    try:
        return float(-rank)
    except (TypeError, ValueError):
        return 0.0


# Public alias so other retrievers (e.g. TechniqueRetriever) can share the
# normalization without reaching into a private helper.
bm25_to_positive = _bm25_to_positive
