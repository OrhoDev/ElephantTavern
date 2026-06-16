"""
Narrative Context Engine (NCE) - Lane A canon lore retrieval and injection.

Combines:
- ST-style activation primitives (constant entries, primary key OR over scan buffer,
  inclusion groups, insertion order).
- BM25 detection + 1-hop graph expansion + paragraph-level chunk targeting.
- Salience decay across turns with gravity-tier prompt placement.

Operates over `worlds/<id>/lorebooks/*.json` and synthetic entries derived from
`worlds/<id>/world.json` sections. Hard rules (Lane C), techniques (Lane M), and
episodic memory (Lane B) live elsewhere and are NOT routed through this engine.
"""

from engine.nce._models import (
    ActiveChunk,
    GraphEdge,
    GraphNode,
    LoreChunk,
    LoreEntry,
    NceConfig,
    NceInjectionResult,
)
from engine.nce.engine import NceEngine

__all__ = [
    "ActiveChunk",
    "GraphEdge",
    "GraphNode",
    "LoreChunk",
    "LoreEntry",
    "NceConfig",
    "NceInjectionResult",
    "NceEngine",
]
