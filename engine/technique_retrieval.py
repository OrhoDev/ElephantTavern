"""
Lane M (Mechanics) retriever - FTS5/BM25 over technique descriptions.

Replaces the Ollama-backed HybridRetriever for techniques. Worlds rarely have
more than a few hundred techniques, so lexical search is faster, deterministic,
and saves the GPU for the narrator LLM.

Permission gating mirrors the previous behavior: only techniques the active
character is allowed to use are eligible. If nothing scores, we fall back to
the allowed list so the prompt still names what the PC can do.
"""

from __future__ import annotations

import sqlite3
import threading
from typing import Any, Dict, List, Set

from engine.nce.index import bm25_to_positive, sanitize_query


def _split_root(name: str) -> str:
    return (name or "").split(":", 1)[0].strip()


def _is_allowed_technique(title: str, root: str, allowed: Set[str]) -> bool:
    if not allowed:
        # No permission list means no gate - accept everything.
        return True
    if title in allowed:
        return True
    if root and root in allowed:
        return True
    if root and any(a.startswith(root + ":") for a in allowed):
        return True
    return False


class TechniqueRetriever:
    """In-memory FTS5 BM25 index over `techniques.json` style data.

    Only depends on Python stdlib (`sqlite3`) and the shared NCE sanitizer.
    Output shape matches the legacy HybridRetriever so callers in
    `build_prompt` keep working.
    """

    def __init__(self, techniques: Dict[str, str], config: Dict[str, Any] | None = None) -> None:
        self.techniques: Dict[str, str] = dict(techniques or {})
        self.config: Dict[str, Any] = config or {}
        rag_cfg = self.config.get("rag") or {}
        self.enabled: bool = bool(rag_cfg.get("enabled", True))
        self.top_k: int = int(rag_cfg.get("top_k", 6))
        self.max_chars: int = int(rag_cfg.get("max_chars", 2500))
        self.permission_fallback_inject: bool = bool(rag_cfg.get("permission_fallback_inject", True))

        self.last_debug: Dict[str, Any] = {}
        self._documents: List[Dict[str, Any]] = []
        self._docs_by_id: Dict[str, Dict[str, Any]] = {}

        self._lock = threading.RLock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.execute(
            """
            CREATE VIRTUAL TABLE techniques_fts USING fts5(
                doc_id UNINDEXED,
                title,
                root,
                body,
                tokenize='porter unicode61'
            )
            """
        )
        self._build_index()

    # ----------------------------------------------------------------- index

    def _build_index(self) -> None:
        with self._lock:
            cur = self.conn.cursor()
            for tech_name, tech_desc in self.techniques.items():
                root = _split_root(tech_name)
                doc_id = f"tech::{tech_name}"
                text = f"{tech_name}\n{tech_desc}".strip()
                doc = {
                    "id": doc_id,
                    "source_type": "technique",
                    "title": tech_name,
                    "root": root,
                    "text": text,
                }
                self._documents.append(doc)
                self._docs_by_id[doc_id] = doc
                cur.execute(
                    "INSERT INTO techniques_fts (doc_id, title, root, body) VALUES (?, ?, ?, ?)",
                    (doc_id, tech_name, root, tech_desc or ""),
                )
            self.conn.commit()

    # --------------------------------------------------------------- public

    def retrieve(
        self,
        query_text: str,
        allowed_techniques: List[str] | None,
        top_k: int | None = None,
        max_chars: int | None = None,
    ) -> List[Dict[str, Any]]:
        if not self.enabled:
            self.last_debug = {
                "enabled": False,
                "reason": "rag_disabled",
                "path": "techniques_fts",
                "query_preview": (query_text or "")[:120],
            }
            return []
        if not (query_text or "").strip():
            self.last_debug = {
                "enabled": True,
                "reason": "empty_query",
                "path": "techniques_fts",
                "query_preview": "",
            }
            return []
        if not self._documents:
            self.last_debug = {
                "enabled": True,
                "reason": "no_documents_indexed",
                "path": "techniques_fts",
                "query_preview": query_text[:120],
            }
            return []

        allowed: Set[str] = set(allowed_techniques or [])
        k = int(top_k) if top_k is not None else self.top_k
        mc_limit = int(max_chars) if max_chars is not None else self.max_chars

        sanitized = sanitize_query(query_text)
        ranked: List[Dict[str, Any]] = []
        rejected_by_permission = 0

        if sanitized:
            try:
                with self._lock:
                    rows = self.conn.execute(
                        """
                        SELECT doc_id, bm25(techniques_fts) AS rank
                        FROM techniques_fts
                        WHERE techniques_fts MATCH ?
                        ORDER BY rank
                        LIMIT ?
                        """,
                        (sanitized, max(k * 6, 12)),
                    ).fetchall()
            except sqlite3.OperationalError:
                rows = []
            for doc_id, rank in rows:
                doc = self._docs_by_id.get(doc_id)
                if not doc:
                    continue
                if not _is_allowed_technique(doc["title"], doc["root"], allowed):
                    rejected_by_permission += 1
                    continue
                ranked.append({"score": bm25_to_positive(rank), **doc})

        permission_inject_used = False
        if not ranked and allowed and self.permission_fallback_inject:
            seen: Set[str] = set()
            for doc in self._documents:
                if not _is_allowed_technique(doc["title"], doc["root"], allowed):
                    continue
                if doc["id"] in seen:
                    continue
                seen.add(doc["id"])
                ranked.append({"score": 0.001, **doc})
            ranked.sort(key=lambda d: (d.get("title") or "").lower())
            ranked = ranked[: max(k, 1)]
            permission_inject_used = bool(ranked)

        # Pack under the char budget.
        selected: List[Dict[str, Any]] = []
        used_chars = 0
        for doc in ranked[: max(k, 1) * 2]:
            block = doc.get("text") or ""
            if not block:
                continue
            if used_chars + len(block) > mc_limit:
                continue
            selected.append(doc)
            used_chars += len(block)
            if len(selected) >= k:
                break

        self.last_debug = {
            "enabled": True,
            "reason": "ok",
            "path": "techniques_fts",
            "mode": "bm25",
            "query_preview": query_text[:180],
            "top_k": k,
            "max_chars": mc_limit,
            "documents_total": len(self._documents),
            "allowed_techniques_count": len(allowed),
            "permission_rejections": rejected_by_permission,
            "candidates_above_threshold": len(ranked),
            "selected_count": len(selected),
            "permission_fallback_inject": permission_inject_used,
            "selected": [
                {
                    "id": d.get("id"),
                    "title": d.get("title"),
                    "source_type": d.get("source_type"),
                    "score": round(float(d.get("score", 0.0)), 4),
                    "snippet": str(d.get("text") or "").strip().replace("\n", " ")[:180],
                }
                for d in selected
            ],
        }
        return selected

    def retrieve_mentioned(self, query_text: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """
        Lane R mention pass - FTS over all techniques without permission gating.
        """
        if not self.enabled:
            self.last_debug = {
                "enabled": False,
                "reason": "rag_disabled",
                "path": "techniques_fts_mentioned",
                "query_preview": (query_text or "")[:120],
            }
            return []
        if not (query_text or "").strip():
            return []
        if not self._documents:
            return []

        k = max(int(top_k), 1)
        sanitized = sanitize_query(query_text)
        ranked: List[Dict[str, Any]] = []
        if sanitized:
            try:
                with self._lock:
                    rows = self.conn.execute(
                        """
                        SELECT doc_id, bm25(techniques_fts) AS rank
                        FROM techniques_fts
                        WHERE techniques_fts MATCH ?
                        ORDER BY rank
                        LIMIT ?
                        """,
                        (sanitized, max(k * 4, 8)),
                    ).fetchall()
            except sqlite3.OperationalError:
                rows = []
            seen: Set[str] = set()
            for doc_id, rank in rows:
                doc = self._docs_by_id.get(doc_id)
                if not doc or doc_id in seen:
                    continue
                seen.add(doc_id)
                ranked.append({"score": bm25_to_positive(rank), **doc})
                if len(ranked) >= k:
                    break
        return ranked

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
