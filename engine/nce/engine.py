"""
NceEngine - public façade. Owns the compiled catalog + FTS5 index and runs
one R&I turn against a scan buffer.

A single instance is held by `StateManager`. Per-turn flow:

    result = engine.run_turn(history=ctx["history"],
                             scene=ctx["scene"],
                             extras=[user_input, npc_decisions],
                             active_state=session_meta.get("nce_active") or [])

Caller writes `result.world_block` into the prompt and persists
`result.next_active` back onto the session for next turn.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List

from engine.nce.activation import (
    activate,
    build_scan_buffer,
    filter_lorebook_entries,
    resolve_inclusion_groups,
    scan_parts,
)
from engine.nce.compiler import (
    compile_world,
    deserialize_entries,
    is_stale,
    read_index,
    write_index,
)
from engine.nce.index import FtsIndex
from engine.nce.models import (
    ActiveChunk,
    GraphNode,
    LoreChunk,
    LoreEntry,
    NceConfig,
    NceInjectionResult,
)

logger = logging.getLogger(__name__)


class NceEngine:
    def __init__(
        self,
        world_path: Path,
        entries: List[LoreEntry],
        chunks: List[LoreChunk],
        graph: Dict[str, GraphNode],
        config: NceConfig,
    ) -> None:
        self.world_path = Path(world_path)
        self.entries = entries
        self.chunks = chunks
        self.graph = graph
        self.config = config
        self._entries_by_id: Dict[str, LoreEntry] = {e.id: e for e in entries}
        self._chunks_by_entry: Dict[str, List[LoreChunk]] = {}
        for c in chunks:
            self._chunks_by_entry.setdefault(c.parent_entry_id, []).append(c)
        self.fts = FtsIndex()
        self.fts.populate(entries, chunks)


    @classmethod
    def load(cls, world_path: Path, world_config: Dict[str, Any] | None = None) -> "NceEngine":
        """
        Read cached `nce_index.json`, recompile if missing/stale, and build
        the in-memory FTS index. Always returns an engine - even if empty.
        """
        world_path = Path(world_path)
        cfg = NceConfig.from_dict((world_config or {}).get("nce") or {})

        payload = read_index(world_path)
        if is_stale(world_path, payload):
            payload = compile_world(world_path)
            try:
                write_index(world_path, payload)
            except OSError as exc:
                logger.warning("[NCE] could not persist index for %s: %s", world_path, exc)

        entries, chunks, graph = deserialize_entries(payload)
        return cls(world_path, entries, chunks, graph, cfg)

    @classmethod
    def persist_compiled_index(cls, world_path: Path) -> Dict[str, Any]:
        """Compile lore and write ``nce_index.json`` without building in-memory FTS."""
        world_path = Path(world_path)
        payload = compile_world(world_path)
        try:
            write_index(world_path, payload)
        except OSError as exc:
            logger.warning("[NCE] could not persist index for %s: %s", world_path, exc)
        return payload

    @classmethod
    def recompile(cls, world_path: Path, world_config: Dict[str, Any] | None = None) -> "NceEngine":
        """Force recompile (used after card import / world save)."""
        world_path = Path(world_path)
        payload = cls.persist_compiled_index(world_path)
        cfg = NceConfig.from_dict((world_config or {}).get("nce") or {})
        entries, chunks, graph = deserialize_entries(payload)
        return cls(world_path, entries, chunks, graph, cfg)


    def run_turn(
        self,
        history: List[str] | None,
        scene: str,
        extras: Iterable[str] | None = None,
        active_state: List[Dict[str, Any]] | None = None,
        max_token_budget: int | None = None,
        forced_entry_ids: Iterable[str] | None = None,
        muted_entry_ids: Iterable[str] | None = None,
        intent_boost_multiplier: float = 1.25,
        present_character_ids: Iterable[str] | None = None,
        mention_text: str | None = None,
    ) -> NceInjectionResult:
        if not self.config.enabled:
            return NceInjectionResult.empty(reason="nce_disabled")
        if not self.entries:
            return NceInjectionResult.empty(reason="no_entries")

        cfg = self.config
        # Per-turn budget override (waterfall pipeline). We don't mutate
        # `self.config` so concurrent callers see consistent defaults.
        budget_cap = int(max_token_budget) if max_token_budget is not None else int(cfg.max_token_budget)
        if budget_cap <= 0:
            return NceInjectionResult.empty(reason="zero_budget")

        muted_set = {str(x).strip() for x in (muted_entry_ids or []) if str(x).strip()}
        forced_set = {
            str(x).strip()
            for x in (forced_entry_ids or [])
            if str(x).strip() and str(x).strip() not in muted_set
        }
        eligible_entries = [e for e in self.entries if e.id not in muted_set]
        lore_dropped: List[str] = []
        if present_character_ids is not None:
            eligible_entries, lore_dropped = filter_lorebook_entries(
                eligible_entries,
                present_ids=present_character_ids,
                mention_text=mention_text or "",
                whole_word=cfg.match_whole_words,
            )
            muted_set |= {str(eid) for eid in lore_dropped if str(eid).strip()}
            forced_set -= muted_set

        scan = build_scan_buffer(history or [], cfg.scan_depth, scene=scene, extras=extras)
        # Newest first: the index reads only the first words of a long question.
        newest_first = scan_parts(history or [], cfg.scan_depth, scene=scene, extras=extras)[::-1]

        # 1. ST activation gate - constants always; others need primary key hit.
        constants, keyword_hits = activate(eligible_entries, scan, whole_word=cfg.match_whole_words)
        gated = resolve_inclusion_groups(constants + keyword_hits)
        gated_ids = {e.id for e in gated}
        intent_forced = sorted(forced_set - gated_ids)
        gated_ids |= forced_set

        if not gated_ids:
            survivors = self._tick_prior(active_state or [], muted_set)
            return self._assemble(
                immediate=[],
                context=[],
                background=[],
                debug={
                    "path": "nce",
                    "reason": "no_activation",
                    "scan_buffer_chars": len(scan),
                    "constants": [e.id for e in constants],
                    "keyword_hits": [],
                    "intent_forced": intent_forced,
                    "muted_entries": sorted(muted_set),
                    "lore_ineligible": list(lore_dropped),
                    "groups_resolved_to": [],
                    "direct_hits": [],
                    "graph_hits": [],
                    "selected": [],
                    "dropped_by_budget": [],
                    "tokens_used": 0,
                    "budget": budget_cap,
                    "scan_depth": cfg.scan_depth,
                    "decay_rate": cfg.decay_rate,
                },
                next_active=survivors,
            )

        query = "\n".join(newest_first) or (scene or "")

        # 2. The keyword gate decides. BM25 only says how well an entry fits, and it
        #    cannot read every alphabet or the shortest names.
        direct_hits = self._direct_hits(query, gated_ids)
        for entry in keyword_hits:
            if entry.id in gated_ids:
                direct_hits.setdefault(entry.id, 0.0)
        for fid in intent_forced:
            direct_hits.setdefault(fid, cfg.direct_base_score * float(intent_boost_multiplier or 1.0))

        # 3. Graph expansion - walk neighbours of direct hits up to max_graph_depth
        graph_factors = self._graph_expand(
            direct_hits.keys(), exclude=set(direct_hits.keys()), muted=muted_set
        )
        graph_hit_ids = set(graph_factors)

        # 4. Constants - always seeded as direct-hit baseline so authors get
        #    predictable canon even when nothing keyword-fires.
        constant_ids = {e.id for e in constants if e.id in gated_ids}

        # 5. Pick chunks for every active entry
        new_actives = self._select_chunks(
            direct_ids=set(direct_hits.keys()) | constant_ids,
            graph_factors=graph_factors,
            query=query,
            cfg=cfg,
            intent_forced=intent_forced,
            intent_boost_multiplier=float(intent_boost_multiplier or 1.0),
            named_now={
                e.id for e in activate(keyword_hits, str(mention_text or "").lower(), cfg.match_whole_words)[1]
            },
        )

        # 6. Merge with prior session actives (decay ticked, salience refreshed)
        merged = self._merge_with_prior(new_actives, active_state or [], cfg, muted_set)

        # 7. Budget pack - sort by salience desc, fill until token cap
        budgeted, dropped = self._apply_budget(merged, budget_cap)

        # 8. Gravity tiers
        tiers = self._tier_split(budgeted)

        debug = {
            "path": "nce",
            "reason": "ok",
            "scan_buffer_chars": len(scan),
            "constants": [e.id for e in constants],
            "keyword_hits": [e.id for e in keyword_hits],
            "intent_forced": intent_forced,
            "muted_entries": sorted(muted_set),
            "lore_ineligible": list(lore_dropped),
            "groups_resolved_to": sorted(gated_ids),
            "direct_hits": list(direct_hits.keys()),
            "graph_hits": sorted(graph_hit_ids),
            "graph_factors": {k: round(v, 3) for k, v in sorted(graph_factors.items())},
            "max_graph_depth": cfg.max_graph_depth,
            "selected": [
                {
                    "chunk_id": ac.chunk_id,
                    "entry_id": ac.parent_entry_id,
                    "title": self._entries_by_id.get(ac.parent_entry_id).title
                    if ac.parent_entry_id in self._entries_by_id else "",
                    "tokens": ac.token_count,
                    "salience": round(ac.salience, 3),
                    "hit_type": ac.hit_type,
                    "turns_since_trigger": ac.turns_since_trigger,
                    "snippet": str(ac.text or "").strip().replace("\n", " ")[:200],
                }
                for ac in budgeted
            ],
            "dropped_by_budget": dropped,
            "tokens_used": sum(ac.token_count for ac in budgeted),
            "budget": budget_cap,
            "scan_depth": cfg.scan_depth,
            "decay_rate": cfg.decay_rate,
        }

        return self._assemble(
            immediate=tiers["immediate"],
            context=tiers["context"],
            background=tiers["background"],
            debug=debug,
            next_active=[_serialise_active(ac) for ac in budgeted],
        )


    def _direct_hits(self, query: str, allowed: set) -> Dict[str, float]:
        # Every entry, not the best few: other lore must not push out what was named.
        ranked = self.fts.query_entries(query, limit=max(1, len(self.entries)))
        return {eid: score for eid, score in ranked if eid in allowed}

    def _graph_expand(
        self, seed_ids: Iterable[str], exclude: set, muted: set | None = None
    ) -> Dict[str, float]:
        """Breadth-first neighbour walk. Returns ``{entry_id: path_factor}``.

        The factor is the product of the edge weights along the best path,
        attenuated by ``graph_hop_decay`` for every hop past the first, so a
        distant association contributes less than an immediate one. Traversal
        stops when a path can no longer clear ``min_salience`` or when
        ``max_graph_nodes`` entries have been collected.
        """
        cfg = self.config
        max_depth = int(cfg.max_graph_depth)
        if max_depth <= 0:
            return {}

        muted = muted or set()
        node_cap = max(0, int(cfg.max_graph_nodes))
        out: Dict[str, float] = {}
        seen: set = set(exclude) | set(muted)
        frontier: List[tuple[str, float]] = [
            (sid, 1.0) for sid in seed_ids if sid not in muted
        ]

        for depth in range(1, max_depth + 1):
            if not frontier or (node_cap and len(out) >= node_cap):
                break
            hop_scale = cfg.graph_hop_decay ** (depth - 1)
            next_frontier: Dict[str, float] = {}

            for sid, carried in frontier:
                node = self.graph.get(sid)
                if not node:
                    continue
                for edge in node.edges:
                    tid = edge.target_id
                    if tid in seen or tid in muted:
                        continue
                    entry = self._entries_by_id.get(tid)
                    if entry is None or not entry.enabled:
                        continue
                    factor = carried * float(edge.weight or 0.0) * hop_scale
                    if factor <= 0 or cfg.graph_base_score * factor < cfg.min_salience:
                        continue
                    if factor > next_frontier.get(tid, 0.0):
                        next_frontier[tid] = factor

            if not next_frontier:
                break

            # Strongest associations first, so the breadth cap keeps the best.
            for tid, factor in sorted(
                next_frontier.items(), key=lambda kv: kv[1], reverse=True
            ):
                if node_cap and len(out) >= node_cap:
                    break
                out[tid] = factor
                seen.add(tid)

            frontier = [(tid, out[tid]) for tid in next_frontier if tid in out]

        return out

    def _select_chunks(
        self,
        direct_ids: set,
        graph_factors: Dict[str, float],
        query: str,
        cfg: NceConfig,
        intent_forced: Iterable[str] | None = None,
        intent_boost_multiplier: float = 1.25,
        named_now: Iterable[str] = (),
    ) -> List[ActiveChunk]:
        active: List[ActiveChunk] = []
        all_ids = list(direct_ids | set(graph_factors))
        if not all_ids:
            return active
        forced_set = {str(x) for x in (intent_forced or []) if str(x).strip()}

        ranked_chunks = self.fts.query_chunks_in_entries(
            query, all_ids, per_entry_limit=max(1, cfg.max_chunks_per_entry)
        )
        chunks_by_entry: Dict[str, List] = {}
        entry_best_bm25: Dict[str, float] = {}
        for cid, eid, score in ranked_chunks:
            score_f = float(score or 0.0)
            chunks_by_entry.setdefault(eid, []).append((cid, score_f))
            prev = entry_best_bm25.get(eid, 0.0)
            if score_f > prev:
                entry_best_bm25[eid] = score_f
        max_bm25 = max(entry_best_bm25.values()) if entry_best_bm25 else 0.0

        for eid in all_ids:
            if eid in direct_ids:
                base = cfg.direct_base_score
                hit_type = "direct"
            else:
                base = cfg.graph_base_score * float(graph_factors.get(eid, 1.0))
                hit_type = "graph"
            if eid in forced_set or eid in named_now:
                base = max(base, cfg.direct_base_score * float(intent_boost_multiplier or 1.0))
                hit_type = "intent" if eid in forced_set else hit_type
            entry = self._entries_by_id.get(eid)
            if entry and entry.constant and eid in direct_ids and eid not in forced_set:
                hit_type = "constant"
                base = max(base, float(cfg.constant_base_score))

            # Fold normalized entry BM25 into base so FTS ranking affects packing.
            if max_bm25 > 0 and eid in entry_best_bm25:
                base = base + 0.2 * (entry_best_bm25[eid] / max_bm25)

            picked = chunks_by_entry.get(eid) or []
            if not picked:
                # Fallback: the start of the entry, one paragraph for a mere neighbour.
                fallback = self._chunks_by_entry.get(eid) or []
                for first in fallback[: cfg.max_chunks_per_entry if eid in direct_ids else 1]:
                    active.append(ActiveChunk(
                        chunk_id=first.chunk_id,
                        parent_entry_id=eid,
                        text=first.text,
                        token_count=first.token_count,
                        base_score=base,
                        salience=base,
                        turns_since_trigger=0,
                        hit_type=hit_type,
                    ))
                continue

            for cid, _score in picked[: cfg.max_chunks_per_entry]:
                chunk = next(
                    (c for c in self._chunks_by_entry.get(eid, []) if c.chunk_id == cid),
                    None,
                )
                if not chunk:
                    continue
                active.append(ActiveChunk(
                    chunk_id=chunk.chunk_id,
                    parent_entry_id=eid,
                    text=chunk.text,
                    token_count=chunk.token_count,
                    base_score=base,
                    salience=base,
                    turns_since_trigger=0,
                    hit_type=hit_type,
                ))
        return active

    def _tick_prior(self, prior: List[Dict[str, Any]], muted: set | None = None) -> List[Dict[str, Any]]:
        cfg = self.config
        muted = muted or set()
        survivors: List[Dict[str, Any]] = []
        for raw in prior:
            try:
                ac = ActiveChunk(**raw)
            except TypeError:
                continue
            if ac.parent_entry_id in muted:
                continue
            if ac.parent_entry_id not in self._entries_by_id:
                continue
            ac.turns_since_trigger += 1
            ac.salience = ac.base_score * (cfg.decay_rate ** ac.turns_since_trigger)
            if ac.salience >= cfg.min_salience:
                survivors.append(_serialise_active(ac))
        return survivors

    def _merge_with_prior(
        self,
        new_actives: List[ActiveChunk],
        prior: List[Dict[str, Any]],
        cfg: NceConfig,
        muted: set | None = None,
    ) -> List[ActiveChunk]:
        muted = muted or set()
        merged: Dict[str, ActiveChunk] = {}
        for ac in new_actives:
            if ac.parent_entry_id in muted:
                continue
            merged[ac.chunk_id] = ac
        for raw in prior:
            try:
                pac = ActiveChunk(**raw)
            except TypeError:
                continue
            if pac.parent_entry_id in muted:
                continue
            if pac.parent_entry_id not in self._entries_by_id:
                continue
            if pac.chunk_id in merged:
                # Re-triggered this turn - fresh salience already set.
                continue
            pac.turns_since_trigger += 1
            pac.salience = pac.base_score * (cfg.decay_rate ** pac.turns_since_trigger)
            if pac.salience >= cfg.min_salience:
                merged[pac.chunk_id] = pac
        return list(merged.values())

    def _apply_budget(
        self,
        actives: List[ActiveChunk],
        budget: int,
    ) -> tuple[List[ActiveChunk], List[Dict[str, Any]]]:
        actives_sorted = sorted(actives, key=lambda a: -a.salience)
        kept: List[ActiveChunk] = []
        dropped: List[Dict[str, Any]] = []
        used = 0
        for ac in actives_sorted:
            if used + ac.token_count > budget:
                dropped.append({
                    "chunk_id": ac.chunk_id,
                    "salience": round(ac.salience, 3),
                    "tokens": ac.token_count,
                })
                continue
            kept.append(ac)
            used += ac.token_count
        return kept, dropped

    def _tier_split(self, actives: List[ActiveChunk]) -> Dict[str, List[ActiveChunk]]:
        # Thresholds track direct_base_score so lowering the scoring scale does
        # not silently empty the immediate tier.
        scale = float(self.config.direct_base_score) or 1.0
        immediate_at = 0.8 * scale
        context_at = 0.4 * scale

        immediate: List[ActiveChunk] = []
        context: List[ActiveChunk] = []
        background: List[ActiveChunk] = []
        for ac in actives:
            if ac.salience > immediate_at:
                immediate.append(ac)
            elif ac.salience >= context_at:
                context.append(ac)
            else:
                background.append(ac)
        return {"immediate": immediate, "context": context, "background": background}


    def _assemble(
        self,
        immediate: List[ActiveChunk],
        context: List[ActiveChunk],
        background: List[ActiveChunk],
        debug: Dict[str, Any],
        next_active: List[Dict[str, Any]],
    ) -> NceInjectionResult:
        immediate_text = self._render_section("Immediate", immediate)
        context_text = self._render_section("Context", context)
        background_text = self._render_section("Background", background)

        # Background first, context next, immediate at the bottom of the
        # static-world block (gravity = closest to scene). Real depth-0
        # placement (between scene and user action) is layered separately by
        # context.build_prompt via `immediate_text`.
        world_parts = [t for t in (background_text, context_text) if t]
        world_block = "\n\n".join(world_parts)

        return NceInjectionResult(
            world_block=world_block,
            immediate_block=immediate_text,
            context_block=context_text,
            background_block=background_text,
            debug=debug,
            next_active=next_active,
        )

    def _render_section(self, label: str, actives: List[ActiveChunk]) -> str:
        if not actives:
            return ""
        lines = [f"## {label}"]
        for ac in actives:
            entry = self._entries_by_id.get(ac.parent_entry_id)
            title = entry.title if entry else ac.parent_entry_id
            lines.append(f"[{title}] {ac.text.strip()}")
        return "\n".join(lines)


    def constants_only_fallback(self, max_chars: int = 800) -> str:
        """
        Produce a deterministic, constants-only world-rules snippet. Used when
        full NCE retrieval comes back empty (e.g. no scan buffer keywords hit
        anything) so the narrator still sees baseline canon.
        """
        if max_chars <= 0:
            return ""
        constants = [e for e in self.entries if e.enabled and e.constant]
        if not constants:
            return ""
        constants.sort(key=lambda e: (-int(e.insertion_order or 0), e.title or e.id))
        used = 0
        lines: List[str] = []
        for entry in constants:
            head = (entry.content or "").strip()
            if not head:
                continue
            paragraph = head.split("\n\n", 1)[0].strip()
            if not paragraph:
                continue
            block = f"[{entry.title or entry.id}] {paragraph}"
            if used + len(block) + 1 > max_chars:
                # Truncate the last block instead of overflowing.
                remaining = max_chars - used - 1
                if remaining > 60:
                    lines.append(block[:remaining].rstrip() + "…")
                break
            lines.append(block)
            used += len(block) + 1
        return "\n".join(lines)

    def build_referee_world_context(
        self,
        scene: str,
        user_input: str,
        budget_chars: int = 800,
    ) -> Dict[str, str]:
        """
        Compact world context for the referee: reuses the canon FTS + activation
        but with a tight char budget and no session decay state. Returns
        `{entry_title: chunk_text}`.
        """
        out: Dict[str, str] = {}
        if not self.entries or budget_chars <= 0:
            return out
        # Tokens ~ chars/4; convert the char budget into the engine's token cap.
        token_cap = max(1, budget_chars // 4)
        result = self.run_turn(
            history=[],
            scene=scene or "",
            extras=[user_input or ""],
            active_state=[],
            max_token_budget=token_cap,
        )
        used = 0
        # Pack immediate first, then context, then background - same gravity
        # the narrator sees, but flat for the referee's compact JSON.
        for ac in result.next_active:
            entry = self._entries_by_id.get(ac.get("parent_entry_id", ""))
            if not entry:
                continue
            text = (ac.get("text") or "").strip()
            if not text:
                continue
            title = entry.title or entry.id
            if title in out:
                continue
            slice_len = min(len(text), max(0, budget_chars - used - len(title) - 4))
            if slice_len <= 0:
                break
            snippet = text[:slice_len].rstrip()
            out[title] = snippet
            used += len(snippet) + len(title) + 4
            if used >= budget_chars:
                break
        if not out:
            fallback = self.constants_only_fallback(max_chars=budget_chars)
            if fallback:
                out["__constants__"] = fallback
        return out

    def close(self) -> None:
        try:
            self.fts.close()
        except Exception:
            pass


def _serialise_active(ac: ActiveChunk) -> Dict[str, Any]:
    return asdict(ac)
