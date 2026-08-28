"""
Lane M (Mechanics) retriever - FTS5/BM25 over technique catalogs.

Worlds rarely have more than a few hundred techniques, so lexical search is
faster, deterministic, and saves the GPU for the narrator LLM.

Permission gating: only techniques the active character is allowed to use are
eligible. If nothing scores, we fall back to the allowed list so the prompt still
names what the PC can do.

Items and statuses share the same FTS for Lane R mention search; Lane M
``retrieve`` keeps technique-only hits (permission-gated).
"""

from __future__ import annotations

import sqlite3
import threading
from typing import Any, Dict, List, Optional, Set

from engine.catalog_text import (
    format_item_index_text,
    format_item_prompt_block,
    format_status_index_text,
    format_status_prompt_block,
    format_technique_index_text,
    format_technique_prompt_block,
    normalize_technique_entry,
)
from engine.nce.index import bm25_to_positive, sanitize_query


def _split_root(name: str) -> str:
    return (name or "").split(":", 1)[0].strip()


def _allowed_lower(allowed: Set[str]) -> Set[str]:
    return {str(a).strip().lower() for a in allowed if str(a).strip()}


def _is_allowed_technique(doc: Dict[str, Any], allowed: Set[str]) -> bool:
    if not allowed:
        # No permission list means no gate - accept everything.
        return True
    allowed_l = _allowed_lower(allowed)
    title = str(doc.get("title") or "").strip()
    name = str(doc.get("name") or "").strip()
    root = str(doc.get("root") or _split_root(title)).strip()
    for cand in (title, name, root):
        if cand and cand.lower() in allowed_l:
            return True
        if cand and any(a.startswith(cand.lower() + ":") for a in allowed_l):
            return True
    if root and any(a.startswith(root.lower() + ":") for a in allowed_l):
        return True
    return False


class TechniqueRetriever:
    """In-memory FTS5 BM25 index over catalog entries.

    ``techniques`` may be ``{id: description}`` (legacy tests) or
    ``{id: entry dict}`` from ``resolve_techniques_catalog``.
    """

    def __init__(
        self,
        techniques: Dict[str, Any],
        config: Dict[str, Any] | None = None,
        *,
        items: Optional[Dict[str, Any]] = None,
        statuses: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.techniques: Dict[str, str] = {}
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
            CREATE VIRTUAL TABLE catalog_fts USING fts5(
                doc_id UNINDEXED,
                title,
                root,
                source_type UNINDEXED,
                body,
                tokenize='porter unicode61'
            )
            """
        )
        self._index_techniques(techniques or {})
        self._index_items(items or {})
        self._index_statuses(statuses or {})
        self.conn.commit()

    def _add_doc(
        self,
        *,
        source_type: str,
        title: str,
        name: str,
        root: str,
        body: str,
        text: str,
    ) -> None:
        title = str(title or "").strip()
        if not title:
            return
        doc_id = f"{source_type}::{title}"
        doc = {
            "id": doc_id,
            "source_type": source_type,
            "title": title,
            "name": name or title,
            "root": root,
            "text": text,
            "body": body,
        }
        self._documents.append(doc)
        self._docs_by_id[doc_id] = doc
        self.conn.execute(
            "INSERT INTO catalog_fts (doc_id, title, root, source_type, body) VALUES (?, ?, ?, ?, ?)",
            (doc_id, title, root, source_type, body or ""),
        )

    def _index_techniques(self, techniques: Dict[str, Any]) -> None:
        for key, val in (techniques or {}).items():
            entry = normalize_technique_entry(str(key), val)
            tid = str(entry.get("id") or key).strip()
            if not tid:
                continue
            prompt = format_technique_prompt_block(entry)
            self.techniques[tid] = prompt
            body = format_technique_index_text(entry)
            self._add_doc(
                source_type="technique",
                title=tid,
                name=str(entry.get("name") or tid),
                root=_split_root(tid),
                body=body,
                text=prompt,
            )

    def _index_items(self, items: Dict[str, Any]) -> None:
        for key, val in (items or {}).items():
            if isinstance(val, dict):
                entry = dict(val)
            else:
                entry = {"description": str(val or "")}
            iid = str(entry.get("id") or key).strip()
            if not iid:
                continue
            entry.setdefault("id", iid)
            entry.setdefault("name", entry.get("name") or iid)
            self._add_doc(
                source_type="item",
                title=iid,
                name=str(entry.get("name") or iid),
                root=_split_root(iid),
                body=format_item_index_text(entry),
                text=format_item_prompt_block(entry),
            )

    def _index_statuses(self, statuses: Dict[str, Any]) -> None:
        for key, val in (statuses or {}).items():
            if isinstance(val, dict):
                entry = dict(val)
            else:
                entry = {"description": str(val or "")}
            sid = str(entry.get("id") or key).strip()
            if not sid:
                continue
            entry.setdefault("id", sid)
            entry.setdefault("name", entry.get("name") or sid)
            self._add_doc(
                source_type="status",
                title=sid,
                name=str(entry.get("name") or sid),
                root=_split_root(sid),
                body=format_status_index_text(entry),
                text=format_status_prompt_block(entry),
            )

    def _match(
        self,
        query_text: str,
        *,
        source_type: Optional[str],
        limit: int,
    ) -> List[tuple]:
        sanitized = sanitize_query(query_text)
        if not sanitized:
            return []
        try:
            with self._lock:
                if source_type:
                    return self.conn.execute(
                        """
                        SELECT doc_id, bm25(catalog_fts) AS rank
                        FROM catalog_fts
                        WHERE catalog_fts MATCH ? AND source_type = ?
                        ORDER BY rank
                        LIMIT ?
                        """,
                        (sanitized, source_type, limit),
                    ).fetchall()
                return self.conn.execute(
                    """
                    SELECT doc_id, bm25(catalog_fts) AS rank
                    FROM catalog_fts
                    WHERE catalog_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (sanitized, limit),
                ).fetchall()
        except sqlite3.OperationalError:
            return []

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
        tech_docs = [d for d in self._documents if d.get("source_type") == "technique"]
        if not tech_docs:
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

        ranked: List[Dict[str, Any]] = []
        rejected_by_permission = 0

        for doc_id, rank in self._match(query_text, source_type="technique", limit=max(k * 6, 12)):
            doc = self._docs_by_id.get(doc_id)
            if not doc:
                continue
            if not _is_allowed_technique(doc, allowed):
                rejected_by_permission += 1
                continue
            ranked.append({"score": bm25_to_positive(rank), **doc})

        permission_inject_used = False
        if not ranked and allowed and self.permission_fallback_inject:
            seen: Set[str] = set()
            for doc in tech_docs:
                if not _is_allowed_technique(doc, allowed):
                    continue
                if doc["id"] in seen:
                    continue
                seen.add(doc["id"])
                ranked.append({"score": 0.001, **doc})
            ranked.sort(key=lambda d: (d.get("title") or "").lower())
            ranked = ranked[: max(k, 1)]
            permission_inject_used = bool(ranked)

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
            "documents_total": len(tech_docs),
            "allowed_techniques_count": len(allowed),
            "permission_rejections": rejected_by_permission,
            "candidates_above_threshold": len(ranked),
            "selected_count": len(selected),
            "permission_fallback_inject": permission_inject_used,
            "selected": [
                {
                    "id": d.get("id"),
                    "title": d.get("title"),
                    "name": d.get("name"),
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
        Lane R mention pass - FTS over techniques, items, and statuses
        without permission gating.
        """
        if not self.enabled:
            self.last_debug = {
                "enabled": False,
                "reason": "rag_disabled",
                "path": "catalog_fts_mentioned",
                "query_preview": (query_text or "")[:120],
            }
            return []
        if not (query_text or "").strip():
            return []
        if not self._documents:
            return []

        k = max(int(top_k), 1)
        ranked: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for doc_id, rank in self._match(query_text, source_type=None, limit=max(k * 4, 8)):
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
