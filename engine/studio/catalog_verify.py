"""
Verify that Studio-authored catalog data resolves and reaches retrieval (Lane M).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.catalog_patches import read_item_patches, read_technique_patches
from engine.catalog_resolve import resolve_items_catalog, resolve_techniques_catalog
from engine.state_manager import StateManager


def verify_world_catalog(
    world_id: str,
    *,
    query: str = "",
    allowed_techniques: Optional[List[str]] = None,
    top_k: int = 5,
    max_chars: int = 800,
) -> Dict[str, Any]:
    """Return resolved catalog + optional retrieval probe for a world."""
    wid = (world_id or "").strip().lower()
    patches_t = read_technique_patches(wid)
    patches_i = read_item_patches(wid)
    resolved_t = resolve_techniques_catalog(wid)
    resolved_i = resolve_items_catalog(wid)

    sm = None
    try:
        sm = StateManager(world_name=wid, enable_retriever=True)
        allowed = [str(x).strip() for x in (allowed_techniques or []) if str(x).strip()]

        retrieval: List[Dict[str, Any]] = []
        retrieval_debug: Dict[str, Any] = {}
        if query.strip():
            retrieval = sm.retrieve_knowledge(
                query.strip(),
                allowed,
                top_k=top_k,
                max_chars=max_chars,
            )
            retrieval_debug = sm.get_retrieval_debug() if hasattr(sm, "get_retrieval_debug") else {}

        sample_t: Dict[str, str] = {}
        for tid in list(resolved_t.keys())[:5]:
            entry = resolved_t[tid]
            desc = ""
            if isinstance(entry, dict):
                desc = str(entry.get("description") or "")[:160]
            else:
                desc = str(entry)[:160]
            patch = patches_t.get(tid)
            sample_t[tid] = desc
            if patch:
                sample_t[f"{tid}__patched"] = str(
                    patch.get("description") if isinstance(patch, dict) else patch
                )[:160]

        return {
            "world_id": wid,
            "technique_patch_ids": sorted(patches_t.keys()),
            "item_patch_ids": sorted(patches_i.keys()),
            "resolved_technique_count": len(resolved_t),
            "resolved_item_count": len(resolved_i),
            "indexed_technique_count": len(sm.techniques or {}),
            "config_technique_ids": list((sm.config or {}).get("techniques") or []),
            "config_item_ids": list((sm.config or {}).get("items") or []),
            "sample_techniques": sample_t,
            "retrieval_query": query.strip(),
            "retrieval_allowed": allowed,
            "retrieval_hits": [
                {
                    "title": h.get("title"),
                    "source_type": h.get("source_type"),
                    "text_preview": str(h.get("text") or "")[:200],
                }
                for h in retrieval
            ],
            "retrieval_debug": retrieval_debug,
            "applies_to_runtime": {
                "catalog_loaded": len(resolved_t) > 0 or len(patches_t) > 0,
                "retriever_built": sm.retriever is not None,
                "patches_merge": bool(patches_t),
            },
        }
    finally:
        if sm is not None:
            sm.close()
