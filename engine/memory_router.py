"""Resolve per-session memory settings: extraction tier and embedding availability.

Episodic writes go through the analyst stage in :mod:`engine.pipeline`.
Do not add a second memory writer on the play loop.
"""

from __future__ import annotations

from typing import Optional


def resolve_memory_router_tier(mode: str, override: Optional[str] = None) -> str:
    if override and str(override).strip().upper() in {"A", "B", "C", "API"}:
        o = str(override).strip().upper()
        return "A" if o == "API" else o
    return "A" if (mode or "").lower() == "api" else "B"


def resolve_memory_embeddings_enabled(config: Optional[dict] = None) -> bool:
    cfg = config or {}
    rag = cfg.get("rag") or {}
    if not rag.get("enabled", True):
        return False
    try:
        from engine.embedding import probe_embedder

        return probe_embedder(cfg)
    except Exception:
        return False
