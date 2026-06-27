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
from typing import Any, Dict, Iterable, List, Optional

from engine.nce.activation import activate, build_scan_buffer, resolve_inclusion_groups
from engine.nce.compiler import (
    compile_world,
    deserialize_entries,
    is_stale,
    read_index,
    write_index,
)
from engine.nce.index import FtsIndex
from engine.nce._models import (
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

    # ------------------------------------------------------------- factories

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
    def recompile(cls, world_path: Path, world_config: Dict[str, Any] | None = None) -> "NceEngine":
        """Force recompile (used after card import / world save)."""
        world_path = Path(world_path)
        payload = compile_world(world_path)
        try:
            write_index(world_path, payload)
        except OSError as exc:
            logger.warning("[NCE] could not persist index for %s: %s", world_path, exc)
        cfg = NceConfig.from_dict((world_config or {}).get("nce") or {})
        entries, chunks, graph = deserialize_entries(payload)
        return cls(world_path, entries, chunks, graph, cfg)

    # ----------------------------------------------------------------- turn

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

        scan = build_scan_buffer(history or [], cfg.scan_depth, scene=scene, extras=extras)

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

        query = scan if scan else (scene or "")

        # 2. Direct hits via BM25 (restricted to gated entries)
        direct_hits = self._direct_hits(query, gated_ids, cfg)
        for fid in intent_forced:
            direct_hits.setdefault(fid, cfg.direct_base_score * float(intent_boost_multiplier or 1.0))

        # 3. Graph expansion - pull 1-hop neighbours of direct hits
        graph_hit_ids = self._graph_expand(direct_hits.keys(), exclude=set(direct_hits.keys()), muted=muted_set)

        # 4. Constants - always seeded as direct-hit baseline so authors get
        #    predictable canon even when nothing keyword-fires.
        constant_ids = {e.id for e in constants if e.id in gated_ids}

        # 5. Pick chunks for every active entry
        new_actives = self._select_chunks(
            direct_ids=set(direct_hits.keys()) | constant_ids,
            graph_ids=graph_hit_ids,
            query=query,
            cfg=cfg,
            intent_forced=intent_forced,
            intent_boost_multiplier=float(intent_boost_multiplier or 1.0),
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
            "groups_resolved_to": sorted(gated_ids),
            "direct_hits": list(direct_hits.keys()),
            "graph_hits": sorted(graph_hit_ids),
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

    # ------------------------------------------------------------- internals

    def _direct_hits(self, query: str, allowed: set, cfg: NceConfig) -> Dict[str, float]:
        ranked = self.fts.query_entries(query, limit=max(8, len(allowed)))
        out: Dict[str, float] = {}
        for eid, score in ranked:
            if eid in allowed:
                out[eid] = score
        return out

    def _graph_expand(self, seed_ids: Iterable[str], exclude: set, muted: set | None = None) -> set:
        if self.config.max_graph_depth <= 0:
            return set()
        muted = muted or set()
        out: set = set()
        for sid in seed_ids:
            if sid in muted:
                continue
            node = self.graph.get(sid)
            if not node:
                continue
            for edge in node.edges:
                if edge.target_id in exclude:
                    continue
                if edge.target_id in muted:
                    continue
                if edge.target_id not in self._entries_by_id:
                    continue
                tgt = self._entries_by_id[edge.target_id]
                if not tgt.enabled:
                    continue
                out.add(edge.target_id)
        return out

    def _select_chunks(
        self,
        direct_ids: set,
        graph_ids: set,
        query: str,
        cfg: NceConfig,
        intent_forced: Iterable[str] | None = None,
        intent_boost_multiplier: float = 1.25,
    ) -> List[ActiveChunk]:
        active: List[ActiveChunk] = []
        all_ids = list(direct_ids | graph_ids)
        if not all_ids:
            return active
        forced_set = {str(x) for x in (intent_forced or []) if str(x).strip()}

        ranked_chunks = self.fts.query_chunks_in_entries(
            query, all_ids, per_entry_limit=max(1, cfg.max_chunks_per_entry)
        )
        chunks_by_entry: Dict[str, List] = {}
        for cid, eid, score in ranked_chunks:
            chunks_by_entry.setdefault(eid, []).append((cid, score))

        for eid in all_ids:
            base = cfg.direct_base_score if eid in direct_ids else cfg.graph_base_score
            hit_type = "direct" if eid in direct_ids else "graph"
            if eid in forced_set:
                base = max(base, cfg.direct_base_score * float(intent_boost_multiplier or 1.0))
                hit_type = "intent"
            entry = self._entries_by_id.get(eid)
            if entry and entry.constant and eid in direct_ids and eid not in forced_set:
                hit_type = "constant"

            picked = chunks_by_entry.get(eid) or []
            if not picked:
                # Fallback: first paragraph of the entry.
                fallback = self._chunks_by_entry.get(eid) or []
                if fallback:
                    first = fallback[0]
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
        immediate: List[ActiveChunk] = []
        context: List[ActiveChunk] = []
        background: List[ActiveChunk] = []
        for ac in actives:
            if ac.salience > 0.8:
                immediate.append(ac)
            elif ac.salience >= 0.4:
                context.append(ac)
            else:
                background.append(ac)
        return {"immediate": immediate, "context": context, "background": background}

    # --------------------------------------------------------------- output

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

    # ---------------------------------------------------------- fallback API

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
