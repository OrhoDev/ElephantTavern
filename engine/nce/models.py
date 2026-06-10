"""NCE data structures."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class LoreEntry:
    """Authored canon entry. Backward compatible with ST `character_book` shape."""
    id: str
    title: str
    keys: List[str]
    content: str
    enabled: bool = True
    constant: bool = False
    insertion_order: int = 100
    group: str = ""
    source: str = ""  # e.g. "lorebook:alex" or "world:section_lore_chunk_0"


@dataclass
class LoreChunk:
    chunk_id: str
    parent_entry_id: str
    text: str
    token_count: int


@dataclass
class GraphEdge:
    target_id: str
    weight: float = 1.0


@dataclass
class GraphNode:
    entry_id: str
    edges: List[GraphEdge] = field(default_factory=list)


@dataclass
class ActiveChunk:
    """Per-session salience-tracked chunk awaiting decay/budget pass."""
    chunk_id: str
    parent_entry_id: str
    text: str
    token_count: int
    base_score: float
    salience: float
    turns_since_trigger: int
    hit_type: str  # "direct" | "graph" | "constant"


@dataclass
class NceConfig:
    enabled: bool = True
    scan_depth: int = 4
    max_token_budget: int = 1500
    decay_rate: float = 0.65
    min_salience: float = 0.1
    max_graph_depth: int = 1
    max_chunks_per_entry: int = 2
    match_whole_words: bool = False
    direct_base_score: float = 1.0
    graph_base_score: float = 0.4
    constant_base_score: float = 1.0

    @classmethod
    def from_dict(cls, raw: Any) -> "NceConfig":
        if not isinstance(raw, dict):
            return cls()
        valid = {f for f in cls.__dataclass_fields__}
        kwargs = {k: v for k, v in raw.items() if k in valid}
        try:
            return cls(**kwargs)
        except TypeError:
            return cls()


@dataclass
class NceInjectionResult:
    """Output of one NCE turn - ready for prompt assembly."""
    world_block: str            # full gravity-split string for [1] STATIC WORLD STATE
    immediate_block: str        # depth_0 - placed nearest to user action
    context_block: str          # depth_2
    background_block: str       # depth_4
    debug: Dict[str, Any]
    next_active: List[Dict[str, Any]]  # serialised ActiveChunks for session_meta persistence

    @classmethod
    def empty(cls, reason: str = "") -> "NceInjectionResult":
        return cls(
            world_block="",
            immediate_block="",
            context_block="",
            background_block="",
            debug={
                "path": "nce",
                "reason": reason or "empty",
                "constants": [],
                "keyword_hits": [],
                "groups_resolved_to": [],
                "direct_hits": [],
                "graph_hits": [],
                "selected": [],
                "dropped_by_budget": [],
                "tokens_used": 0,
            },
            next_active=[],
        )
