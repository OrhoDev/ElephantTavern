"""
Retrieve typed memory for narrator prompt injection.

Default episodic ranking is reciprocal rank fusion of BM25 (FTS5), semantic
(sqlite-vec) candidates, and entity-mention hits. Optional graph relation chains
may append leftover slots.
Set ``memory_retrieval_mode: legacy_fill`` to restore BM25-first fill.

This module is the public barrel. Implementation lives in sibling modules:
``retrieval_fuse``, ``retrieval_bm25``, ``retrieval_semantic``,
``retrieval_witness``, ``retrieval_graph``, ``retrieval_prompt``,
``mentions``.
Tests monkeypatch names here.
"""

from engine.memory.schema import get_db_connection  # noqa: F401
from engine.memory.retrieval_fuse import (  # noqa: F401
    DEFAULT_RRF_K,
    _collapse_same_turn,
    _episodic_fuse_id,
    _episodic_payload_rank,
    _prefer_episodic_row,
    _row_event_id,
    _stable_id,
    candidate_limit,
    fuse_episodic_hits,
    merge_retrieval_windows,
    prepare_episodic_lane,
    reciprocal_rank_fusion,
    rerank_episodic_shortlist,
    shortlist_limit,
)
from engine.memory.retrieval_bm25 import (  # noqa: F401
    DEFAULT_MEMORY_DECAY_RATE,
    _WITNESS_FILTER_SQL,
    _has_episodic_scope,
    _sanitize_fts_query,
    _session_scope_clause,
    _temporal_order_sql,
    _turn_cap_clause,
    cap_hits_to_current_turn,
    exclude_turn_numbers,
    normalize_session_scope,
    search_events_bm25,
    search_events_bm25_witnessed,
)
from engine.memory.retrieval_semantic import (  # noqa: F401
    EMBEDDING_DIM,
    OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_TIMEOUT,
    SEMANTIC_K_CAP,
    SEMANTIC_K_FLOOR,
    SEMANTIC_K_MULT,
    SQLITE_VEC_DIM,
    _SQLITE_VEC_AVAILABLE,
    _budget_rag_min_score,
    _embed_and_store_event,
    _event_type_for_id,
    _filter_semantic,
    _search_events_semantic_rows,
    _search_semantic_safe,
    _search_semantic_witnessed_safe,
    _sqlite_vec,
    backfill_embeddings,
    embed_text,
    embed_text_with_meta,
    filter_semantic_hits,
    get_embedding,
    search_events_semantic,
    search_events_semantic_witnessed,
    semantic_ann_k,
    semantic_relevance,
)
from engine.memory.retrieval_graph import (  # noqa: F401
    query_relations_graph,
    query_relations_recursive,
)
from engine.memory.retrieval_witness import (  # noqa: F401
    MEMORY_RETRIEVAL_MODE_LEGACY_FILL,
    MEMORY_RETRIEVAL_MODE_RRF,
    _filter_witnessed_rows,
    _memory_retrieval_mode,
    _record_lane_debug,
    _retrieve_witnessed_episodic_legacy_fill,
    retrieve_witnessed_episodic,
)
from engine.memory.retrieval_prompt import (  # noqa: F401
    _append_graph_hits,
    _filter_scene_public_rows,
    _lookup_turn_events,
    _retrieve_memory_context_legacy_fill,
    broaden_memory_query,
    enrich_session_recall_hits,
    expand_milestone_hits_to_turns,
    filter_episodic_hits_for_prompt,
    recall_hits_for_prompt,
    retrieve_memory_context,
    scene_public_turn_numbers,
)
