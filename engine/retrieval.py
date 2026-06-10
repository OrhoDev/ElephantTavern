import math
from typing import Dict, List, Set

import requests


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def _tokenize(text: str) -> Set[str]:
    return {tok for tok in "".join(c.lower() if c.isalnum() else " " for c in text).split() if len(tok) > 2}


def _lexical_overlap_score(query: str, doc_text: str) -> float:
    q = _tokenize(query)
    d = _tokenize(doc_text)
    if not q or not d:
        return 0.0
    inter = len(q.intersection(d))
    union = len(q.union(d))
    if union == 0:
        return 0.0
    return inter / union


class HybridRetriever:
    """
    Heuristic-filtered semantic retriever:
    1) Rank docs by embedding similarity (or lexical fallback).
    2) Deterministically gate technique docs against active permissions.
    """

    def __init__(self, techniques: Dict, world_rules: Dict, config: Dict):
        self.techniques = techniques or {}
        self.world_rules = world_rules or {}
        self.config = config or {}
        self.rag_cfg = self.config.get("rag", {})
        self.enabled = self.rag_cfg.get("enabled", True)
        self.model = self.rag_cfg.get("embedding_model", "nomic-embed-text")
        self.url = self.rag_cfg.get("ollama_url", "http://localhost:11434")
        self.threshold = float(self.rag_cfg.get("threshold", 0.35))
        self.top_k = int(self.rag_cfg.get("top_k", 6))
        self.max_chars = int(self.rag_cfg.get("max_chars", 2500))
        self.embed_timeout = float(self.rag_cfg.get("embed_timeout_sec", 8.0))
        self.documents: List[Dict] = []
        self.embeddings_ready = False
        self.ollama_available = False
        self._ollama_probed = False
        self._last_probe_status = None
        self.last_debug: Dict = {}
        self._build_index()

    def _embed(self, text: str) -> List[float]:
        payload = {"model": self.model, "prompt": text}
        try:
            # Older Ollama endpoint
            r = requests.post(f"{self.url}/api/embeddings", json=payload, timeout=self.embed_timeout)
            if r.ok:
                data = r.json()
                if isinstance(data.get("embedding"), list):
                    return data["embedding"]
        except Exception:
            pass
        try:
            # Newer Ollama endpoint
            r = requests.post(
                f"{self.url}/api/embed",
                json={"model": self.model, "input": text},
                timeout=self.embed_timeout,
            )
            if r.ok:
                data = r.json()
                emb = data.get("embeddings")
                if isinstance(emb, list) and emb and isinstance(emb[0], list):
                    return emb[0]
        except Exception:
            pass
        return []

    def _probe_ollama(self) -> bool:
        try:
            r = requests.get(f"{self.url}/api/tags", timeout=min(self.embed_timeout, 0.5))
            status = bool(r.ok)
        except Exception:
            status = False
        if self._last_probe_status is None or self._last_probe_status != status:
            if status:
                print(f"[RAG] Ollama reachable at {self.url} (semantic retrieval enabled).")
            else:
                print(f"[RAG] Ollama unreachable at {self.url} (falling back to lexical retrieval).")
            self._last_probe_status = status
        return status

    def _build_index(self):
        """
        Pure in-memory catalog only. No HTTP here - avoids blocking /api/init and roster.
        Embeddings run lazily inside retrieve() (query + small candidate pool).
        """
        docs: List[Dict] = []

        # Technique corpus
        for tech_name, tech_desc in self.techniques.items():
            root = tech_name.split(":", 1)[0].strip()
            docs.append(
                {
                    "id": f"tech::{tech_name}",
                    "source_type": "technique",
                    "title": tech_name,
                    "root": root,
                    "text": f"{tech_name}\n{tech_desc}",
                    "embedding": [],
                }
            )

        # World rules corpus
        for section, section_text in self.world_rules.items():
            docs.append(
                {
                    "id": f"rule::{section}",
                    "source_type": "world_rule",
                    "title": section,
                    "root": "",
                    "text": f"{section}\n{section_text}",
                    "embedding": [],
                }
            )

        self.documents = docs
        self.embeddings_ready = False

    def _is_allowed_technique(self, doc: Dict, allowed: Set[str]) -> bool:
        if doc.get("source_type") != "technique":
            return True
        title = doc.get("title", "")
        root = doc.get("root", "")

        # Exact technique allowed
        if title in allowed:
            return True
        # Root allowed
        if root in allowed:
            return True
        # Sub-technique allowed by root prefix
        if any(a.startswith(root + ":") for a in allowed):
            return True
        return False

    def retrieve(
        self,
        query_text: str,
        allowed_techniques: List[str],
        top_k: int = None,
        max_chars: int = None,
    ) -> List[Dict]:
        if not self.enabled:
            self.last_debug = {
                "enabled": False,
                "reason": "rag_disabled",
                "query_preview": (query_text or "")[:120],
            }
            return []
        if not query_text.strip():
            self.last_debug = {
                "enabled": True,
                "reason": "empty_query",
                "query_preview": "",
            }
            return []
        if not self.documents:
            self.last_debug = {
                "enabled": True,
                "reason": "no_documents_indexed",
                "query_preview": query_text[:120],
            }
            return []

        if not self._ollama_probed:
            self.ollama_available = self._probe_ollama()
            self._ollama_probed = True

        allowed = set(allowed_techniques or [])
        k = top_k if top_k is not None else self.top_k
        mc_limit = int(max_chars) if max_chars is not None else self.max_chars
        blend_lex = float(self.rag_cfg.get("blend_lexical", 0.25))
        rerank_pool = int(self.rag_cfg.get("semantic_rerank_pool", 40))

        rejected_by_permission = 0
        lexical_ranked: List[tuple] = []
        for d in self.documents:
            if not self._is_allowed_technique(d, allowed):
                rejected_by_permission += 1
                continue
            lx = _lexical_overlap_score(query_text, d.get("text", ""))
            lexical_ranked.append((lx, d))
        lexical_ranked.sort(key=lambda x: x[0], reverse=True)

        eq_max = int(self.rag_cfg.get("embed_query_max_chars", 4000))
        embed_slice = (query_text or "")[:eq_max]

        q_emb: List[float] = []
        semantic_skip_reason = None
        if self.ollama_available:
            q_emb = self._embed(embed_slice)
            if not q_emb:
                semantic_skip_reason = "empty_query_embedding"
        else:
            semantic_skip_reason = "ollama_unreachable"

        scored: List[Dict] = []
        if q_emb:
            mode = "semantic"
            pool = lexical_ranked[: max(rerank_pool, k * 6)]
            for lx, d in pool:
                emb = d.get("embedding") or []
                if not emb:
                    emb = self._embed(d["text"])
                    if emb:
                        d["embedding"] = emb
                if emb:
                    sem = _cosine_similarity(q_emb, emb)
                    score = blend_lex * lx + (1.0 - blend_lex) * sem
                else:
                    score = lx
                if score >= self.threshold:
                    scored.append({"score": score, **d})
            if scored:
                self.embeddings_ready = True
        else:
            mode = "lexical_fallback"
            for lx, d in lexical_ranked:
                if lx >= self.threshold:
                    scored.append({"score": lx, **d})

        scored.sort(key=lambda x: x["score"], reverse=True)

        permission_inject_used = False
        if self.rag_cfg.get("permission_fallback_inject", True) and not scored and allowed:
            inj = []
            seen = set()
            for d in self.documents:
                if d.get("source_type") != "technique":
                    continue
                if not self._is_allowed_technique(d, allowed):
                    continue
                tid = d.get("id")
                if tid in seen:
                    continue
                seen.add(tid)
                inj.append({"score": 0.001, **d})
            inj.sort(key=lambda x: (x.get("title") or ""))
            scored = inj[: max(k, 1)]
            permission_inject_used = bool(scored)

        scored.sort(key=lambda x: x["score"], reverse=True)

        selected: List[Dict] = []
        used_chars = 0
        for d in scored[: max(k, 1) * 2]:
            block = d.get("text", "")
            if not block:
                continue
            if used_chars + len(block) > mc_limit:
                continue
            selected.append(d)
            used_chars += len(block)
            if len(selected) >= k:
                break

        self.last_debug = {
            "enabled": True,
            "reason": "ok",
            "mode": mode,
            "embedding_model": self.model,
            "embeddings_ready": self.embeddings_ready,
            "ollama_available": self.ollama_available,
            "query_embed_chars": len(embed_slice),
            "query_embedding_ok": bool(q_emb),
            "semantic_skip_reason": semantic_skip_reason,
            "permission_fallback_inject": permission_inject_used,
            "query_preview": query_text[:180],
            "threshold": self.threshold,
            "top_k": k,
            "max_chars": mc_limit,
            "documents_total": len(self.documents),
            "allowed_techniques_count": len(allowed),
            "permission_rejections": rejected_by_permission,
            "candidates_above_threshold": len(scored),
            "selected_count": len(selected),
            "selected": [
                {
                    "id": d.get("id"),
                    "title": d.get("title"),
                    "source_type": d.get("source_type"),
                    "score": round(float(d.get("score", 0.0)), 4),
                }
                for d in selected
            ],
        }
        return selected
