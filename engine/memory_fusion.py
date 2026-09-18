"""Compatibility shim — RRF helpers live in ``engine.memory.retrieval``."""

from engine.memory.retrieval import (
    DEFAULT_RRF_K,
    candidate_limit,
    filter_semantic_hits,
    fuse_episodic_hits,
    reciprocal_rank_fusion,
    semantic_relevance,
)

__all__ = [
    "DEFAULT_RRF_K",
    "candidate_limit",
    "filter_semantic_hits",
    "fuse_episodic_hits",
    "reciprocal_rank_fusion",
    "semantic_relevance",
]
