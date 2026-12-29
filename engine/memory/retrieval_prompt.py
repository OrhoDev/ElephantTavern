"""Prompt-facing episodic retrieval: pointer expansion, recall, and fusion entry."""

from __future__ import annotations

import logging
from itertools import zip_longest
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from engine.memory.retrieval_bm25 import (
    DEFAULT_MEMORY_DECAY_RATE,
    _has_episodic_scope,
    _session_scope_clause,
    cap_hits_to_current_turn,
    exclude_turn_numbers,
)
from engine.memory.retrieval_fuse import (
    add_meaning_matches,
    candidate_limit,
    fuse_episodic_hits,
    prepare_episodic_lane,
    rerank_episodic_shortlist,
    shortlist_limit,
    _episodic_fuse_id,
)
from engine.memory.retrieval_graph import query_relations_recursive
from engine.memory.retrieval_semantic import _filter_semantic, _search_semantic_safe
from engine.memory.retrieval_witness import (
    MEMORY_RETRIEVAL_MODE_LEGACY_FILL,
    MEMORY_RETRIEVAL_MODE_RRF,
    _memory_retrieval_mode,
    _record_lane_debug,
)
from engine.memory.schema import get_db_connection

logger = logging.getLogger("engine.memory.retrieval")


def _lookup_turn_events(pairs: List[Tuple[Any, int]]) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """Canonical ``type='turn'`` rows for milestone pointers. One query, not N."""
    from engine.memory.identity import coerce_scoped_session_id

    wanted: List[Tuple[int, int]] = []
    seen: set[Tuple[int, int]] = set()
    for session_id, turn_number in pairs:
        sid = coerce_scoped_session_id(session_id)
        if sid is None or turn_number <= 0:
            continue
        key = (int(sid), int(turn_number))
        if key in seen:
            continue
        seen.add(key)
        wanted.append(key)
    if not wanted:
        return {}
    placeholders = ",".join(["(?,?)"] * len(wanted))
    params: List[Any] = [item for pair in wanted for item in pair]
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT e.id, e.turn_number, e.type, e.content, e.session_id, e.witnesses_json
            FROM events e
            INNER JOIN (
                SELECT session_id, turn_number, MAX(id) AS id
                FROM events
                WHERE type = 'turn'
                  AND (session_id, turn_number) IN ({placeholders})
                GROUP BY session_id, turn_number
            ) latest ON latest.id = e.id
            """,
            params,
        ).fetchall()
        return {(int(r["session_id"]), int(r["turn_number"])): dict(r) for r in rows}
    except Exception as exc:
        logger.warning("Turn pointer lookup failed: %s", exc)
        return {}
    finally:
        conn.close()


def expand_milestone_hits_to_turns(hits: List[Dict[str, Any]] | None) -> List[Dict[str, Any]]:
    """Replace ranking hits with the canonical ``type=turn`` quote, or drop them.

    Milestones are ranking documents only. BM25 turn hits are FTS snippets.
    Injection always uses the pointed-to ``events`` row. A missing turn
    (provisional / purged regen) drops a milestone and leaves a non-milestone
    row unchanged.
    """
    rows = [r for r in (hits or []) if isinstance(r, dict)]
    pairs: List[Tuple[Any, int]] = []
    for row in rows:
        try:
            turn_no = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            pairs.append((row.get("session_id"), turn_no))
    turns = _lookup_turn_events(pairs) if pairs else {}
    from engine.memory.identity import coerce_scoped_session_id

    out: List[Dict[str, Any]] = []
    for row in rows:
        kind = str(row.get("type") or "").strip().lower()
        try:
            turn_no = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        sid = coerce_scoped_session_id(row.get("session_id"))
        turn = turns.get((int(sid), turn_no)) if sid is not None and turn_no > 0 else None
        if turn:
            content = str(turn.get("content") or "").strip()
            if not content:
                if kind == "milestone":
                    continue
                out.append(row)
                continue
            expanded = dict(row)
            expanded["id"] = turn.get("id")
            expanded["type"] = "turn"
            expanded["content"] = content
            expanded["witnesses_json"] = turn.get("witnesses_json")
            expanded["session_id"] = turn.get("session_id", sid)
            expanded["turn_number"] = turn_no
            out.append(expanded)
            continue
        if kind == "milestone":
            continue
        out.append(row)
    return out


def _filter_scene_public_rows(
    rows: list[dict] | None,
    scene_names: list[str] | None,
    also_allow: Callable[[dict], bool] | None = None,
) -> list[dict]:
    """Drop private episodic hits when a scene roster is supplied.

    ``also_allow`` is the caller's exception, for beats it will label.
    """
    if scene_names is None:
        return list(rows or [])
    from engine.witness_utils import event_is_scene_public

    return [
        r
        for r in (rows or [])
        if event_is_scene_public(r.get("witnesses_json"), scene_names)
        or (also_allow is not None and also_allow(r))
    ]


def scene_public_turn_numbers(
    turn_numbers: Sequence[Any] | None,
    *,
    session_id: int | None = None,
    session_scope: Sequence[Any] | None = None,
    scene_names: list[str] | None = None,
) -> set[int]:
    """Subset of ``turn_numbers`` the current scene is allowed to be reminded of.

    Session recall searches ``session_turns``, which stores narration text with no
    witness data, so the witness set is read back from the canonical ``events`` row
    for each turn. A turn with no event row is dropped when a scene roster is
    supplied: missing witness data must not become a public side channel. A turn
    with several rows is public only if all of them are. Query failure drops
    every turn: epistemic isolation fails closed.
    """
    wanted = set()
    for raw in turn_numbers or []:
        try:
            turn_no = int(raw)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            wanted.add(turn_no)
    if not wanted or scene_names is None:
        return wanted

    scope_sql, scope_params = _session_scope_clause(session_id, session_scope)
    placeholders = ",".join("?" * len(wanted))
    ordered = sorted(wanted)
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT e.turn_number, e.witnesses_json
            FROM events e
            WHERE e.type = 'turn'
              AND e.turn_number IN ({placeholders})
              {scope_sql}
            """,
            (*ordered, *scope_params),
        ).fetchall()
    except Exception as exc:
        logger.warning(f"Scene-public recall filter failed: {exc}")
        return set()
    finally:
        conn.close()

    from engine.witness_utils import event_is_scene_public

    verdict: Dict[int, bool] = {}
    for row in rows:
        try:
            turn_no = int(row["turn_number"] or 0)
        except (TypeError, ValueError):
            continue
        allowed = event_is_scene_public(row["witnesses_json"], scene_names)
        verdict[turn_no] = verdict.get(turn_no, True) and allowed
    return {turn_no for turn_no in wanted if verdict.get(turn_no, False)}


def enrich_session_recall_hits(
    save_session_id: str,
    rows: Sequence[Dict[str, Any]] | None,
) -> List[Dict[str, Any]]:
    """Replace FTS snippets with the canonical ``events`` turn quote when present.

    Session recall searches ``session_turns``. Lane B searches ``events``. The
    pointed-to turn row is the same quote both lanes should inject.
    """
    from engine.memory.identity import coerce_scoped_session_id, normalize_memory_event_id

    sid = coerce_scoped_session_id(normalize_memory_event_id(save_session_id))
    parsed: List[Tuple[Dict[str, Any], int]] = []
    pairs: List[Tuple[Any, int]] = []
    for raw in rows or []:
        if not isinstance(raw, dict):
            continue
        try:
            turn_no = int(raw.get("turn_no") or raw.get("turn_number") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        parsed.append((dict(raw), turn_no))
        if sid is not None and turn_no > 0:
            pairs.append((sid, turn_no))
    turns = _lookup_turn_events(pairs) if pairs and sid is not None else {}
    out: List[Dict[str, Any]] = []
    for row, turn_no in parsed:
        tagged = dict(row)
        turn = turns.get((int(sid), turn_no)) if sid is not None and turn_no > 0 else None
        if turn:
            content = str(turn.get("content") or "").strip().replace("\n", " ")
            if content:
                tagged["snippet"] = content[:260]
            tagged["witnesses_json"] = turn.get("witnesses_json")
            tagged["event_id"] = turn.get("id")
            tagged["source"] = "session_recall+events"
        out.append(tagged)
    return out


def recall_hits_for_prompt(
    save_session_id: str,
    query: str,
    *,
    memory_session_id: int | None = None,
    scene_names: list[str] | None = None,
    session_scope: Sequence[Any] | None = None,
    injectable_turns: Iterable[Any] | None = None,
    limit: int = 3,
    search_fn: Callable[..., List[Dict[str, Any]]] | None = None,
    out_debug: dict | None = None,
) -> List[Dict[str, Any]]:
    """Session-recall gap fill that shares Lane B's turn quote and witness rule.

    ``injectable_turns`` should include both Lane B hits and the `<history>` window.
    session_turns carries no witness data, so the scene-public filter here keeps
    recall from becoming a side channel around Lane B's witness rule.
    """
    if search_fn is None:
        from engine.session_store import search_session_turns as search_fn

    cap = max(0, int(limit or 0))
    if cap <= 0:
        return []
    skip: set[int] = set()
    for raw in injectable_turns or []:
        try:
            turn_no = int(raw)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            skip.add(turn_no)
    hits = search_fn(
        save_session_id,
        query,
        limit=cap + len(skip),
        exclude_turn_nos=sorted(skip) or None,
    ) or []
    if skip:
        hits = [h for h in hits if int(h.get("turn_no") or 0) not in skip]
    before_witness = len(hits)
    if scene_names is not None and hits:
        allowed = scene_public_turn_numbers(
            [h.get("turn_no") for h in hits],
            session_id=memory_session_id,
            session_scope=session_scope,
            scene_names=scene_names,
        )
        hits = [h for h in hits if int(h.get("turn_no") or 0) in allowed]
    if out_debug is not None:
        out_debug["witness_dropped"] = before_witness - len(hits)
    return hits[:cap]


def _append_graph_hits(
    results: list[dict],
    seen_ids: set,
    *,
    active_entity_names: list[str] | None,
    total_limit: int,
    session_id: int | None = None,
) -> list[dict]:
    if not active_entity_names or len(results) >= total_limit:
        return results
    for entity_name in active_entity_names[:2]:
        chains = query_relations_recursive(
            entity_name,
            limit_depth=3,
            max_rows=4,
            session_id=session_id,
        )
        for r in chains:
            pseudo_id = (
                f"graph_{r.get('start_name')}_{r.get('end_name')}_"
                f"{r.get('depth')}_{r.get('predicate')}"
            )
            if pseudo_id in seen_ids:
                continue
            strength = float(r.get("compounded_strength") or 0)
            results.append({
                'id': pseudo_id,
                'content': (
                    f"{r.get('chain')} (strength: {strength:.2f}, {r.get('valence', 'neutral')})"
                ),
                'source': 'graph',
                'turn_number': None,
                'type': 'relation',
            })
            seen_ids.add(pseudo_id)
            if len(results) >= total_limit:
                break
        if len(results) >= total_limit:
            break
    return results


def _retrieve_memory_context_legacy_fill(
    query: str,
    session_id: int | None,
    active_entity_names: list[str] | None,
    limit_per_source: int,
    total_limit: int,
    include_graph: bool,
    config: dict | None,
    *,
    current_turn: Optional[int],
    decay_rate: float,
    out_debug: dict | None,
    scene_names: list[str] | None = None,
    session_scope: Sequence[Any] | None = None,
    exclude_turn_nos: Sequence[Any] | None = None,
    allow_embed: bool = True,
    semantic_query: Optional[str] = None,
    context: Optional[dict] = None,
    also_allow: Callable[[dict], bool] | None = None,
) -> list[dict]:
    from engine.memory.retrieval import search_events_bm25

    semantic_text = str(semantic_query or "").strip() or str(query or "")
    results: list[dict] = []
    seen_ids: set = set()

    def _shareable(rows: list) -> list:
        return exclude_turn_numbers(_filter_scene_public_rows(rows, scene_names, also_allow), exclude_turn_nos)

    semantic: list[dict] = []
    bm25: list[dict] = []

    bm25_pre = 0
    semantic_pre = 0
    if _has_episodic_scope(session_id, session_scope):
        # Over-fetch before scene-public filter so later arrivals do not empty the pool.
        _pool = candidate_limit(limit_per_source=limit_per_source, total_limit=total_limit)
        _pool += len(set(exclude_turn_nos or ()))
        bm25_raw = prepare_episodic_lane(
            search_events_bm25(
                query,
                session_id,
                limit=_pool,
                current_turn=current_turn,
                decay_rate=decay_rate,
                session_scope=session_scope,
            )
        )
        bm25_pre = len(bm25_raw or [])
        bm25 = _shareable(bm25_raw)[:limit_per_source]
        for r in bm25:
            key = _episodic_fuse_id(r)
            if key is None or key in seen_ids:
                continue
            r['source'] = 'bm25'
            results.append(r)
            seen_ids.add(key)

        results = cap_hits_to_current_turn(results, current_turn)

        if len(results) < total_limit:
            semantic_raw = prepare_episodic_lane(
                _filter_semantic(
                    _search_semantic_safe(
                        semantic_text,
                        session_id,
                        limit=_pool,
                        config=config,
                        session_scope=session_scope,
                        current_turn=current_turn,
                        allow_embed=allow_embed,
                    ),
                    None,
                )
            )
            semantic_pre = len(semantic_raw or [])
            semantic = _shareable(semantic_raw)[:limit_per_source]
            for r in semantic:
                key = _episodic_fuse_id(r)
                if key is None or key in seen_ids:
                    continue
                r['source'] = 'semantic'
                results.append(r)
                seen_ids.add(key)
                if len(results) >= total_limit:
                    break

        results = cap_hits_to_current_turn(results, current_turn)

    episodic = list(results)
    if include_graph:
        results = _append_graph_hits(
            results,
            seen_ids,
            active_entity_names=active_entity_names,
            total_limit=total_limit,
            session_id=session_id,
        )
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_LEGACY_FILL,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=episodic,
        bm25_pre_filter=bm25_pre,
        semantic_pre_filter=semantic_pre,
        witness_dropped=max(0, (bm25_pre - len(bm25)) + (semantic_pre - len(semantic))),
    )
    results = exclude_turn_numbers(results, exclude_turn_nos)
    return results[:total_limit]


def _keyword_rows(query: str, session_id: int | None, *, limit: int, current_turn: Optional[int],
                  decay_rate: float, session_scope: Sequence[Any] | None) -> list[dict]:
    """Keyword hits, alternating between the recency-weighted order and the plain one.

    Weighted alone, a perfect match from hundreds of turns ago sits below any recent
    turn that shares one common word with the question.
    """
    from engine.memory.retrieval import search_events_bm25

    def _search(**kw: Any) -> list[dict]:
        return search_events_bm25(
            query, session_id, limit=limit, current_turn=current_turn, session_scope=session_scope, **kw
        ) or []

    for extra in ({}, {"any_word": True}):
        weighted = _search(decay_rate=decay_rate, **extra)
        plain = _search(decay_rate=0.0, **extra) if current_turn is not None and decay_rate else []
        out: list[dict] = []
        seen: set = set()
        for pair in zip_longest(weighted, plain):
            for row in pair:
                if row is not None and row.get("id") not in seen:
                    seen.add(row.get("id"))
                    out.append(row)
        if out:
            return out[:limit]
    return []


def retrieve_memory_context(
    query: str,
    session_id: int | None = None,
    active_entity_names: list[str] | None = None,
    limit_per_source: int = 3,
    total_limit: int = 5,
    include_graph: bool = True,
    config: dict | None = None,
    *,
    current_turn: Optional[int] = None,
    decay_rate: float = DEFAULT_MEMORY_DECAY_RATE,
    out_debug: dict | None = None,
    min_score: float | None = None,
    scene_names: list[str] | None = None,
    session_scope: Sequence[Any] | None = None,
    exclude_turn_nos: Sequence[Any] | None = None,
    allow_embed: bool = True,
    semantic_query: Optional[str] = None,
    context: Optional[dict] = None,
    also_allow: Callable[[dict], bool] | None = None,
    meaning_extra: int = 0,
) -> list[dict]:
    """
    Rank-fused episodic retrieval: always-run BM25 + semantic, then optional graph.

    ``semantic_query`` is the string embedded for the vector eye. It defaults
    to ``query``. Callers pass the short subject line here and keep scene
    prose on ``query`` for keyword search only.

    Reciprocal rank fusion orders canonical play beats ``(session_id, turn_number)``
    so a BM25 milestone pointer and a sqlite-vec turn hit collapse to one quote.
    Graph relation chains append only when ``include_graph`` is set and slots remain.

    Pass `include_graph=False` when the caller already injects an authoritative
    relations block (`<offscene_relations>` in the narrator prompt) to
    avoid duplicating the same edges in `<memory_context>`.

    ``scene_names`` restricts episodic hits to scene-public rows (legacy NULL
    witnesses, or every current scene member listed). ``also_allow`` lets the
    caller admit a row it will label. Graph hits are unfiltered.

    ``meaning_extra`` adds that many scenes on top of ``total_limit``, the closest by
    meaning that did not make the cut.

    ``session_scope`` carries branch lineage so a forked playthrough still reads
    the ancestor turns it inherited; without it only ``session_id`` is searched.
    Episodic lanes are skipped when both are missing so a failed session resolve
    cannot dump every save into the narrator prompt. Graph fill still runs.
    """
    from engine.memory.entity_aliases import expand_query_with_entity_aliases

    query = expand_query_with_entity_aliases(query, context)
    if semantic_query:
        semantic_query = expand_query_with_entity_aliases(semantic_query, context)

    if _memory_retrieval_mode(config) == MEMORY_RETRIEVAL_MODE_LEGACY_FILL:
        return _retrieve_memory_context_legacy_fill(
            query,
            session_id,
            active_entity_names,
            limit_per_source,
            total_limit,
            include_graph,
            config,
            current_turn=current_turn,
            decay_rate=decay_rate,
            out_debug=out_debug,
            scene_names=scene_names,
            session_scope=session_scope,
            exclude_turn_nos=exclude_turn_nos,
            allow_embed=allow_embed,
            semantic_query=semantic_query,
            context=context,
            also_allow=also_allow,
        )

    semantic_text = str(semantic_query or "").strip() or str(query or "")
    # Turns already in <history> leave before the cut, or they fill every slot and
    # are then thrown away.
    pool = candidate_limit(limit_per_source=limit_per_source, total_limit=total_limit)
    pool += len(set(exclude_turn_nos or ()))

    def _shareable(rows: list) -> list:
        return exclude_turn_numbers(_filter_scene_public_rows(rows, scene_names, also_allow), exclude_turn_nos)

    bm25_pre = 0
    semantic_pre = 0
    if _has_episodic_scope(session_id, session_scope):
        bm25_raw = prepare_episodic_lane(
            _keyword_rows(
                query,
                session_id,
                limit=pool,
                current_turn=current_turn,
                decay_rate=decay_rate,
                session_scope=session_scope,
            )
        )
        bm25_pre = len(bm25_raw or [])
        bm25 = _shareable(bm25_raw)
        semantic_raw = prepare_episodic_lane(
            _filter_semantic(
                _search_semantic_safe(
                    semantic_text, session_id, limit=pool, config=config, session_scope=session_scope,
                    current_turn=current_turn,
                    allow_embed=allow_embed,
                ),
                min_score,
            )
        )
        semantic_pre = len(semantic_raw or [])
        semantic = _shareable(semantic_raw)
        entity_raw: list[dict] = []
        try:
            from engine.memory.mentions import search_events_by_mentions

            entity_raw = prepare_episodic_lane(
                search_events_by_mentions(
                    query,
                    session_id,
                    limit=pool,
                    session_scope=session_scope,
                    current_turn=current_turn,
                    context=context,
                )
            )
        except Exception:
            entity_raw = []
        entity = _shareable(entity_raw)
        # Cap stays 1 (distractor flood guard); shortlist over-fetch + rerank
        # reorder paraphrase needles without admitting extra semantic-only wrongs.
        results = fuse_episodic_hits(
            bm25,
            semantic,
            total_limit=shortlist_limit(total_limit),
            semantic_only_cap=1,
            entity_rows=entity,
            entity_only_cap=1,
        )
        results = cap_hits_to_current_turn(results, current_turn)
        results = rerank_episodic_shortlist(query, results, total_limit=total_limit)
        bm25 = cap_hits_to_current_turn(bm25, current_turn)
        semantic = cap_hits_to_current_turn(semantic, current_turn)
    else:
        bm25 = []
        semantic = []
        results = []
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_RRF,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=results,
        bm25_pre_filter=bm25_pre,
        semantic_pre_filter=semantic_pre,
        witness_dropped=max(0, (bm25_pre - len(bm25)) + (semantic_pre - len(semantic))),
    )

    if include_graph:
        seen_ids = {r.get("id") for r in results}
        results = _append_graph_hits(
            results,
            seen_ids,
            active_entity_names=active_entity_names,
            total_limit=total_limit,
            session_id=session_id,
        )
    results = exclude_turn_numbers(results, exclude_turn_nos)[:total_limit]
    if meaning_extra <= 0:
        return results
    from engine.memory.turn_notes import search_turn_notes

    notes = search_turn_notes(
        semantic_text, session_id, limit=pool, config=config,
        session_scope=session_scope, current_turn=current_turn,
    )
    found = add_meaning_matches(results, semantic, meaning_extra, _shareable(notes))
    # The note says which part of a long turn to quote.
    note_of = {row["id"]: row["note"] for row in notes}
    return [{**row, "note": note_of.get(row.get("id"), "")} for row in found]


def broaden_memory_query(plan: Dict[str, Any]) -> str:
    """Pick a broader query for a single corrective re-retrieve.

    Prefer ``recall_query`` when it differs from ``memory_query`` (drops history
    tail noise). Else fall back to ``primary_query``. Empty string = no broaden.
    """
    if not isinstance(plan, dict):
        return ""
    memory_q = str(plan.get("memory_query") or "").strip()
    recall_q = str(plan.get("recall_query") or "").strip()
    primary_q = str(plan.get("primary_query") or "").strip()
    if recall_q and recall_q != memory_q:
        return recall_q
    if primary_q and primary_q != memory_q:
        return primary_q
    return ""


def filter_episodic_hits_for_prompt(hits: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Keep injectable episodic rows (same filter as ``<memory_context>`` assembly)."""
    by_turn: Dict[int, Dict[str, Any]] = {}
    for r in prepare_episodic_lane(hits):
        if not isinstance(r, dict):
            continue
        if str(r.get("source") or "") == "graph":
            continue
        if str(r.get("type") or "").strip().lower() not in {"", "turn", "action"}:
            continue
        turn_no = int(r.get("turn_number") or 0)
        if turn_no <= 0:
            continue
        content = str(r.get("content") or "").strip().replace("\n", " ")
        if not content or content.endswith("(No narration block returned.)"):
            continue
        prev = by_turn.get(turn_no)
        rid = int(r.get("id") or 0)
        prev_id = int((prev or {}).get("id") or 0)
        if prev is None or rid >= prev_id:
            by_turn[turn_no] = {**r, "content": content}
    return by_turn
