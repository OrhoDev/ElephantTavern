"""Narrator prompt assembly (`build_prompt`)."""

import os
import re
import time

from engine.context.prompts.blocks import (
    _build_active_relations_block,
    _build_combat_status_block,
    _build_scene_social_map,
    _char_to_narrator_block,
    _narrator_social_scene,
    build_now_read,
    history_window_turn_numbers,
    strip_injectable_history_overlap,
    narration_length_hint as _narration_length_hint,
)
from engine.context.prompts.system import (
    _baseline_world_rules_text,
    _SOCIAL_OMIT_WORLD_RULE_KEYS,
    _clamp_plain_text,
    _last_narrator_narration_string,
    _load_budget,
    _starting_scenario_prompt_block,
    _truncate_at_word_boundary,
    _use_dramatic_protocol,
    apply_token_budget,
)
from engine.context.roster_labels import (
    _defeated_npcs,
    _eligible_npcs,
    _scene_npcs,
    _sort_scene_characters,
    get_active_character,
    user_character_label_for_prompt,
)
from engine.inventory import ensure_state_inventory
from engine.location import (
    build_session_snapshot_text,
    collect_scene_character_locations,
)
from engine.continuation import is_continuation_turn
from engine.memory.campaign_facts import (
    build_subject_query,
    clip_fact_text,
    facts_for_prompt,
    last_player_line as _last_player_line,
    packet_subjects_for_turn,
    resolve_fact_subjects,
    roster_names,
)
from engine.memory_store import (
    get_entity_ids_by_names,
    get_location_parent_map,
    resolve_entity_attributes_for_context,
    world_id_from_context,
)
from engine.message_format import (
    format_user_action_for_prompt,
    neutralize_prompt_markup,
)
from engine.style_steering import build_style_steering_block


def _narrator_world_rules_text(state, context) -> str:
    if not getattr(state, "world_rules", None):
        return ""
    omit = _SOCIAL_OMIT_WORLD_RULE_KEYS if _narrator_social_scene(context) else None
    return _baseline_world_rules_text(state, omit_keys=omit)


def _clip_retrieval_fragment(text: str, max_chars: int = 360) -> str:
    blob = re.sub(r"\s+", " ", str(text or "").strip())
    if len(blob) <= max_chars:
        return blob
    return blob[: max_chars - 3].rstrip() + "..."


def _build_turn_retrieval_plan(context: dict, user_input: str, npc_decisions: str, active_sorted: list, parsed_intent=None) -> dict:
    """
    Build one normalized retrieval plan shared by all retrieval lanes.

    This avoids re-deriving slightly different queries for RAG, NCE, memory,
    recall, and dialogue bank on the same turn.
    """
    user_text = str(user_input or "").strip()
    from engine.continuation import is_continuation_turn

    # Keep the sentinel out of episodic / recall / NCE query strings.
    if is_continuation_turn(user_text):
        user_text = ""
    npc_text = str(npc_decisions or "").strip()
    roster_names = " ".join(
        str(c.get("name") or "").strip() for c in (active_sorted or []) if isinstance(c, dict) and c.get("name")
    )
    intent_extras: list[str] = []
    if parsed_intent:
        from engine.nce.intent_prefetch import extract_intent_retrieval_tokens

        intent_extras = extract_intent_retrieval_tokens(parsed_intent)
    primary_query = " ".join(part for part in [user_text, npc_text, *intent_extras] if part).strip()

    scene_label = str(context.get("scene") or "").strip()
    try:
        from engine.location import scene_display_from_context

        scene_label = scene_display_from_context(context) or scene_label
    except Exception:
        pass

    scene_label = _clip_retrieval_fragment(scene_label, 120)

    last_narr = _last_narrator_narration_string(context.get("history") or [])
    pending = context.get("_pending_turn")
    if isinstance(pending, dict):
        pending_narr = str(pending.get("narration") or "").strip()
        if pending_narr:
            last_narr = pending_narr
    last_narr = _clip_retrieval_fragment(last_narr, 360)

    # Episodic query: recent prose + this turn only. Scene and travel plans live in
    # session_snapshot / analyst state — not duplicated here (avoids stale plan pins).
    memory_parts = [p for p in [last_narr, user_text, npc_text] if p]
    memory_query = " ".join(memory_parts).strip()
    from engine.story_objects import expand_query_with_aliases

    memory_query = expand_query_with_aliases(memory_query, context)
    recall_query = " ".join(
        part
        for part in [user_text, npc_text, roster_names, scene_label, *intent_extras]
        if part
    ).strip()
    recall_query = expand_query_with_aliases(recall_query, context)
    # Roster names stay on recall. They must not sit in the NCE scan buffer,
    # or a person standing in the room wakes every lorebook keyed on their name.
    nce_extras = [t for t in [user_text, npc_text, *intent_extras] if t]
    return {
        "primary_query": primary_query,
        "recall_query": recall_query or primary_query,
        "memory_query": memory_query or primary_query,
        "nce_extras": nce_extras,
        "intent_extras": intent_extras,
    }


def _forbidden_speak_line(user_cn: str) -> str:
    """Tail reminder that the player is not an NPC.

    Default on. Set ET_NARRATOR_OMIT_FORBIDDEN_SPEAK=1 to drop it and compare
    the same turn. Kernel rule 1 still says to open on the world or the NPCs.
    """
    raw = str(os.environ.get("ET_NARRATOR_OMIT_FORBIDDEN_SPEAK") or "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return ""
    return f"FORBIDDEN TO ACT/SPEAK: {user_cn}\n"


def build_prompt(context, user_input, npc_decisions="", tier=None):
    apply_token_budget(context)
    from engine.model_context import apply_context_window_pack, budget_for_pack

    _budget = _load_budget()
    _pack = apply_context_window_pack(
        context,
        global_char_cap=int(getattr(_budget, "prompt_total_max_chars", 24000) or 24000)
        if _budget is not None
        else 24000,
    )
    from engine.turn_history import compact_live_history

    compact_live_history(context)
    if _budget is not None:
        _budget = budget_for_pack(_budget, _pack)
    _pb_t0 = time.monotonic()
    _pb_last = _pb_t0
    _pb_ms: dict = {}

    def _pb_tick(label: str) -> None:
        nonlocal _pb_last
        now = time.monotonic()
        _pb_ms[label] = int((now - _pb_last) * 1000)
        _pb_last = now

    state = context["state_manager"]
    try:
        from engine.memory.policy import refresh_memory_embeddings_flag

        refresh_memory_embeddings_flag(context, getattr(state, "config", None))
    except Exception:
        pass
    active = context["characters"]
    active_sorted = _sort_scene_characters(active)
    te = context.get("token_economy") or {}
    wrmc = te.get("world_rules_max_chars")
    wrmc_i = int(wrmc) if wrmc is not None else None
    force_pruned = bool(te.get("always_pruned_character_profiles"))
    tech_cap = te.get("technique_text_max_chars")
    tech_cap_i = int(tech_cap) if tech_cap is not None else None
    waterfall = None
    if _budget is not None:
        try:
            from engine.prompt_budget import WaterfallSettings, allocate, measure_tier1_for_waterfall

            hist_cap = int(
                te.get("waterfall_tier1_history_chars")
                or getattr(_budget, "waterfall_tier1_history_chars", 2000)
                or 2000
            )
            try:
                hist_turns = max(1, int(context.get("max_his_size", 10) or 10) // 2)
            except (TypeError, ValueError):
                hist_turns = int(te.get("max_history_turns") or 5)
            tier1_chars = measure_tier1_for_waterfall(
                [context.get("scene"), user_input, npc_decisions],
                context.get("history") or [],
                max_history_turns=hist_turns,
                max_history_chars=hist_cap,
            )
            wf_settings = WaterfallSettings.from_token_budget(_budget)
            # Live play no longer injects dialogue-bank few-shots; do not
            # reserve their lane or NCE/memory starve for unused examples.
            wf_settings.dialogue_reserved = 0
            waterfall = allocate(
                wf_settings,
                tier1_chars,
                technique_ceiling=tech_cap_i,
            )
            if waterfall.technique_budget > 0:
                tech_cap_i = min(tech_cap_i or waterfall.technique_budget, waterfall.technique_budget)
                wf_rag = int(waterfall.technique_budget)
                existing_rag = te.get("rag_max_chars")
                if existing_rag is None or int(existing_rag) > wf_rag:
                    te["rag_max_chars"] = wf_rag
            if waterfall.memory_budget > 0:
                te["memory_context_max_chars"] = int(waterfall.memory_budget)
            context["token_economy"] = te
        except Exception as ex:
            waterfall = None
            context["_waterfall_error"] = str(ex)

    turn_count = context.get("turn_count", 0)
    scene_social_map = _build_scene_social_map(context)
    item_catalog = getattr(state, "items_catalog", None) or {}
    parsed_intent = context.get("_parsed_intent")
    retrieval_plan = _build_turn_retrieval_plan(
        context, user_input, npc_decisions, active_sorted, parsed_intent=parsed_intent
    )

    forced_nce_ids: list = []
    intent_prefetch_debug: dict = {}
    nce_engine = getattr(state, "nce", None)
    if parsed_intent and nce_engine is not None:
        from engine.nce.intent_prefetch import resolve_forced_nce_entry_ids

        forced_nce_ids, intent_prefetch_debug = resolve_forced_nce_entry_ids(
            nce_engine,
            retrieval_plan.get("intent_extras") or [],
            techniques=getattr(state, "techniques_catalog", None) or getattr(state, "techniques", None) or {},
        )
    from engine.nce.session_overrides import muted_entry_ids as _nce_muted_ids

    muted_nce_ids = sorted(_nce_muted_ids(context))
    context["_last_intent_prefetch_debug"] = intent_prefetch_debug
    context["_nce_forced_entry_ids"] = forced_nce_ids

    mechanics_block = ""

    # --- Episodic memory first (donate unused budget to NCE via reallocate) ---
    world_text = ""
    retrieval_query = retrieval_plan["primary_query"]
    user_char = get_active_character(context, context.get("user_character", ""))
    allowed_for_user = []
    if user_char:
        allowed_for_user = user_char.get("base_techniques", []) + user_char.get("state", {}).get("unlocked_techniques", [])

    _fact_scene_names = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    _fact_last_narr = _last_narrator_narration_string(context.get("history") or [])
    _fact_pending = context.get("_pending_turn")
    if isinstance(_fact_pending, dict):
        _fact_pending_text = str(_fact_pending.get("narration") or "").strip()
        if _fact_pending_text:
            _fact_last_narr = _fact_pending_text
    _resolved_subjects = resolve_fact_subjects(
        user_input,
        _fact_last_narr,
        roster_names(getattr(state, "characters", None) or {}),
        _fact_scene_names,
        previous_player_line=_last_player_line(context.get("history") or []),
    )
    _cont = is_continuation_turn(user_input) or is_continuation_turn(context)
    # Non-continue turns always refresh sticky subjects (including clear-to-empty).
    # Continue keeps the last named beat via packet_subjects_for_turn remembered list.
    if not _cont:
        if _resolved_subjects:
            context["_named_packet_subjects"] = list(_resolved_subjects)
        else:
            context.pop("_named_packet_subjects", None)
    elif _resolved_subjects:
        context["_named_packet_subjects"] = list(_resolved_subjects)
    _fact_subjects = packet_subjects_for_turn(
        _resolved_subjects,
        context.get("_named_packet_subjects"),
        continuation=_cont,
    )
    _subject_line = "" if _cont else user_input
    _subject_query = build_subject_query(_subject_line, _fact_subjects)
    _fact_rows = facts_for_prompt(context, _subject_query, _fact_subjects)
    _fact_lines: list[str] = []
    for _fact in _fact_rows:
        _fact_text = clip_fact_text(str(_fact.get("text") or ""))
        if not _fact_text:
            continue
        _fact_lines.append(f"- {neutralize_prompt_markup(_fact_text)}")

    _mem_session = (context.get("memory_session_id") or "").strip()
    _mem_k = te.get("memory_top_k")
    _mem_k_i = int(_mem_k) if _mem_k is not None else 5

    # A branch owns only its post-fork events; without lineage it would read as a
    # session with no past. Unforked sessions skip the lineage query entirely.
    _mem_scope: list = []
    if _mem_session and int(context.get("fork_turn_number") or 0) > 0:
        from engine.memory.replay import episodic_lineage_scope

        _mem_scope = episodic_lineage_scope(_mem_session, context)

    _mem_hits: list = []
    _mem_broaden_dbg: dict = {}
    _injectable: dict = {}
    _mem_lane_dbg: dict = {}
    if _mem_session:
        from engine.memory.retrieval import (
            broaden_memory_query,
            filter_episodic_hits_for_prompt,
            merge_retrieval_windows,
            retrieve_memory_context,
        )
        from engine.memory_store import resolve_memory_event_id

        _mem_sid_int = resolve_memory_event_id(context)
        _active_names = [c.get("name") for c in active_sorted if c.get("name")] or None
        _scene_names = [
            str(c.get("name") or "").strip()
            for c in (context.get("characters") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()
        ]
        _mem_query = retrieval_plan["memory_query"]
        _mem_cfg = dict(getattr(state, "config", None) or {})
        _te_mode = te.get("memory_retrieval_mode")
        if _te_mode:
            _mem_cfg["memory_retrieval_mode"] = _te_mode
        try:
            _mem_turn = int(turn_count) if turn_count is not None else None
        except (TypeError, ValueError):
            _mem_turn = None

        _hist_exclude = history_window_turn_numbers(context)
        _mem_total = max(_mem_k_i, 5)
        _primary = str(retrieval_plan.get("primary_query") or "").strip()
        _recent_q = str(_mem_query or "").strip()
        _bm25_current = _primary or _subject_query

        def _search_window(
            query: str,
            debug_out: dict,
            *,
            semantic_query: str | None = None,
            allow_embed: bool = True,
        ) -> list:
            if not query:
                return []
            return retrieve_memory_context(
                query=query,
                session_id=_mem_sid_int,
                active_entity_names=_active_names,
                limit_per_source=_mem_k_i,
                total_limit=_mem_total,
                include_graph=False,
                config=_mem_cfg,
                current_turn=_mem_turn,
                out_debug=debug_out,
                scene_names=_scene_names,
                session_scope=_mem_scope or None,
                exclude_turn_nos=_hist_exclude,
                allow_embed=allow_embed,
                semantic_query=semantic_query,
            )

        _current_dbg: dict = {}
        _recent_dbg: dict = {}
        _current_hits = _search_window(
            _bm25_current or _subject_query or _primary,
            _current_dbg,
            semantic_query=_subject_query or _primary,
            allow_embed=True,
        )
        _recent_hits = []
        if _recent_q and _recent_q != (_subject_query or _primary):
            _recent_hits = _search_window(_recent_q, _recent_dbg, allow_embed=False)
        def _injectable_rows(hits: list) -> list:
            by_turn = filter_episodic_hits_for_prompt(hits)
            rows = []
            seen: set[int] = set()
            for row in hits or []:
                if not isinstance(row, dict):
                    continue
                try:
                    turn_no = int(row.get("turn_number") or 0)
                except (TypeError, ValueError):
                    continue
                if turn_no <= 0 or turn_no not in by_turn or turn_no in seen:
                    continue
                seen.add(turn_no)
                rows.append(by_turn[turn_no])
            return rows

        _mem_hits = merge_retrieval_windows(
            _injectable_rows(_current_hits),
            _injectable_rows(_recent_hits),
            total_limit=_mem_total,
        )
        _mem_lane_dbg.update(_current_dbg)
        _mem_lane_dbg["lineage_segments"] = len(_mem_scope)
        _mem_lane_dbg["windows"] = {
            "current": len(_current_hits),
            "recent": len(_recent_hits),
            "merged": len(_mem_hits),
            "current_query": _primary[:160],
            "recent_query": _recent_q[:160],
        }

        _injectable = {
            int(row["turn_number"]): row
            for row in _mem_hits
            if int(row.get("turn_number") or 0) > 0
        }
        _used_query = _primary or _recent_q
        if te.get("memory_broaden_once") and not _injectable:
            _broad_q = broaden_memory_query(retrieval_plan)
            if _broad_q and _broad_q not in {_primary, _recent_q}:
                _hit_count_before = len(_mem_hits)
                _second_dbg: dict = {}
                _second = _search_window(_broad_q, _second_dbg)
                _second_dbg["lineage_segments"] = len(_mem_scope)
                _second_injectable = filter_episodic_hits_for_prompt(_second)
                _mem_broaden_dbg = {
                    "broadened": True,
                    "broaden_reason": "empty_after_filter",
                    "query_preview_before": _used_query[:160],
                    "query_preview_after": str(_broad_q or "")[:160],
                    "hit_count_before": _hit_count_before,
                }
                _used_query = str(_broad_q or "").strip()
                if _second_injectable:
                    _mem_hits = _second
                    _injectable = _second_injectable
                    _mem_lane_dbg = _second_dbg

        _injectable = strip_injectable_history_overlap(_injectable, context)

    if _injectable:
        try:
            _snippet_cap = int((te or {}).get("episodic_snippet_max_chars") or 1200)
        except (TypeError, ValueError):
            _snippet_cap = 1200
        _snippet_cap = max(220, _snippet_cap)
        from engine.memory.quote_scrub import scrub_retrieved_quote

        _epi_lines = []
        for turn_no in sorted(_injectable.keys()):
            cleaned = scrub_retrieved_quote(
                str(_injectable[turn_no].get("content") or ""),
                context,
            )
            if not cleaned:
                continue
            shown = neutralize_prompt_markup(_truncate_at_word_boundary(cleaned, _snippet_cap))
            _epi_lines.append(f"- Turn {turn_no}: {shown}")
    else:
        _epi_lines = []

    _memory_parts: list[str] = []
    if _fact_lines:
        _memory_parts.append(
            "[FACTS]\n"
            "The name before the arrow is whose record the line is.\n"
            "Those lines are that person's public record for this beat. "
            "Do not invent extra named people, groups or factions, or relationship "
            "claims about them unless they already appear in [FACTS], <history>, or "
            "character cards already in this prompt.\n"
            + "\n".join(_fact_lines)
        )
    if _epi_lines:
        _memory_parts.append("[EPISODIC]\n" + "\n".join(_epi_lines))
    if _memory_parts:
        memory_block = "<memory_context>\n" + "\n".join(_memory_parts) + "\n</memory_context>\n"
    else:
        memory_block = ""

    _mem_char_cap = te.get("memory_context_max_chars")
    if _mem_char_cap is not None and (memory_block or "").strip():
        memory_block = _clamp_plain_text(memory_block, int(_mem_char_cap))

    mech_proc_extra = ""
    mem_dbg = {
        "mode": _mem_lane_dbg.get("mode") or "rrf",
        "session_id": _mem_session,
        "query_preview": str(_subject_query or retrieval_plan.get("primary_query") or "")[:160],
        "fact_count": len(_fact_lines),
        "fact_subjects": list(_fact_subjects),
        "facts": [
            {
                "kind": row.get("kind") or "",
                "score": row.get("score"),
                "snippet": str(row.get("text") or "").strip().replace("\n", " ")[:180],
            }
            for row in _fact_rows[:8]
            if str(row.get("text") or "").strip()
        ],
        "hit_count": len(_mem_hits),
        "bm25_candidates": int(_mem_lane_dbg.get("bm25_candidates") or 0),
        "semantic_candidates": int(_mem_lane_dbg.get("semantic_candidates") or 0),
        "fused_count": int(_mem_lane_dbg.get("fused_count") or 0),
        "bm25_hits": len(_mem_hits),
        "hits": [
            {
                "id": r.get("id"),
                "turn_number": r.get("turn_number"),
                "type": r.get("type"),
                "source": r.get("source"),
                "fusion_score": r.get("fusion_score"),
                "bm25_rank": r.get("bm25_rank"),
                "semantic_rank": r.get("semantic_rank"),
                "snippet": str(r.get("content") or "").strip().replace("\n", " ")[:180],
            }
            for r in _mem_hits[:12]
            if str(r.get("content") or "").strip()
        ],
    }
    if _mem_broaden_dbg:
        mem_dbg.update(_mem_broaden_dbg)
    context["_last_memory_retrieval_debug"] = mem_dbg
    if (mech_proc_extra or "").strip():
        mechanics_block = (mechanics_block or "").rstrip() + "\n\n" + mech_proc_extra.strip()

    # Donate unused memory budget into NCE before packing lore.
    if waterfall is not None:
        try:
            from engine.prompt_budget import reallocate_unused

            reallocate_unused(
                waterfall,
                nce_used=0,
                memory_used=len(memory_block or ""),
                favor="nce",
            )
            if waterfall.memory_budget > 0:
                te["memory_context_max_chars"] = int(waterfall.memory_budget)
            context["token_economy"] = te
            context["_last_waterfall_debug"] = waterfall.to_debug()
        except Exception as ex:
            context["_waterfall_realloc_error"] = str(ex)

    recall_block = ""
    recall_limit = int(te.get("recall_top_k") or 3)
    # Session recall: player line only, and only when episodic hits are empty.
    # History-window turns are dropped inside recall_hits_for_prompt.
    if _mem_session and recall_limit > 0 and len(_injectable) < 1:
        from engine.memory.retrieval import recall_hits_for_prompt
        # Look up on the prompts barrel so runtime's patch bridge still applies.
        from engine.context.prompts import search_session_turns

        _recall_skip = set(_injectable.keys()) | set(_hist_exclude)
        _recall_dbg: dict = {}
        recall_hits = recall_hits_for_prompt(
            _mem_session,
            retrieval_plan["primary_query"],
            memory_session_id=_mem_sid_int,
            scene_names=_scene_names,
            session_scope=_mem_scope or None,
            injectable_turns=_recall_skip,
            limit=recall_limit,
            search_fn=search_session_turns,
            out_debug=_recall_dbg,
        )
        user_needle = re.sub(r"\s+", " ", str(user_input or "")).strip().lower()
        filtered_hits = []
        for row in recall_hits:
            snippet = str(row.get("snippet") or "").replace("\n", " ").strip()
            if not snippet:
                continue
            hay = re.sub(r"[\[\]]", "", snippet).lower()
            if (
                user_needle
                and len(user_needle) >= 20
                and user_needle[:80] in hay
            ):
                continue
            filtered_hits.append(row)
        recall_hits = filtered_hits

        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(retrieval_plan.get("primary_query") or "")[:160],
            "hit_count": len(recall_hits),
            "hits": len(recall_hits),
            "witness_dropped": int(_recall_dbg.get("witness_dropped") or 0),
            "limit": recall_limit,
            "selected": [
                {
                    "turn_number": int(r.get("turn_no") or 0),
                    "snippet": str(r.get("snippet") or "").replace("\n", " ").strip()[:180],
                }
                for r in recall_hits
                if str(r.get("snippet") or "").strip()
            ],
        }
        if recall_hits:
            recall_lines = []
            for r in recall_hits:
                turn_no = int(r.get("turn_no") or 0)
                snippet = str(r.get("snippet") or "").replace("\n", " ").strip()
                if snippet:
                    recall_lines.append(
                        f"- Turn {turn_no}: {neutralize_prompt_markup(snippet[:260])}"
                    )
            if recall_lines:
                recall_block = (
                    "<recall_context>\n[SESSION_RECALL]\n"
                    + "\n".join(recall_lines)
                    + "\n</recall_context>\n"
                )
    else:
        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(retrieval_plan.get("primary_query") or "")[:160],
            "hit_count": 0,
            "hits": 0,
            "limit": recall_limit,
            "selected": [],
            "skipped": True,
            "reason": (
                "no_session"
                if not _mem_session
                else ("recall_disabled" if recall_limit <= 0 else "episodic_sufficient")
            ),
        }

    _pb_tick("memory_ms")

    rag_k = te.get("rag_top_k")
    rag_mc = te.get("rag_max_chars")
    nce_budget_chars = int(waterfall.nce_budget) if waterfall and waterfall.nce_budget > 0 else None
    # NCE packs by estimated tokens, the waterfall allocates characters.
    from engine.prompt_budget import chars_to_tokens

    nce_budget_tokens = chars_to_tokens(nce_budget_chars)
    from engine.nce.activation import present_lore_keys

    _lore_present = present_lore_keys(active_sorted)
    _lore_mention = str(user_input or "")
    if hasattr(state, "run_retrieval_bundle"):
        try:
            retrieval_bundle = state.run_retrieval_bundle(
                query_text=retrieval_query,
                allowed_techniques=allowed_for_user,
                rag_top_k=int(rag_k) if rag_k is not None else None,
                rag_max_chars=int(rag_mc) if rag_mc is not None else None,
                history=context.get("history") or [],
                scene=context.get("scene") or "",
                extras=retrieval_plan["nce_extras"],
                active_state=context.get("nce_active") or [],
                nce_budget_tokens=nce_budget_tokens,
                forced_entry_ids=forced_nce_ids or None,
                muted_entry_ids=muted_nce_ids or None,
                include_dialogue=False,
                present_character_ids=_lore_present,
                mention_text=_lore_mention,
            )
        except Exception as ex:
            retrieval_bundle = {
                "retrieved": [],
                "retrieval_debug": {},
                "nce_result": None,
                "exchanges": [],
                "dialogue_debug": {},
            }
            context["_last_nce_debug"] = {"path": "nce", "error": str(ex)}
    else:
        # Legacy / partial state managers: every lane is optional here, so a
        # missing method degrades that lane instead of killing the turn.
        def _lane(method_name: str, default, **kwargs):
            fn = getattr(state, method_name, None)
            if not callable(fn):
                return default
            try:
                return fn(**kwargs)
            except Exception as ex:
                context.setdefault("_retrieval_lane_errors", {})[method_name] = str(ex)
                return default

        retrieval_bundle = {
            "retrieved": _lane(
                "retrieve_knowledge",
                [],
                query_text=retrieval_query,
                allowed_techniques=allowed_for_user,
                top_k=int(rag_k) if rag_k is not None else None,
                max_chars=int(rag_mc) if rag_mc is not None else None,
            ),
            "retrieval_debug": _lane("get_retrieval_debug", {}),
            "nce_result": _lane(
                "run_lore_context",
                None,
                history=context.get("history") or [],
                scene=context.get("scene") or "",
                extras=retrieval_plan["nce_extras"],
                active_state=context.get("nce_active") or [],
                max_token_budget=nce_budget_tokens,
                forced_entry_ids=forced_nce_ids or None,
                muted_entry_ids=muted_nce_ids or None,
                present_character_ids=_lore_present,
                mention_text=_lore_mention,
            ),
            "exchanges": [],
            "dialogue_debug": {"skipped": "unused"},
        }

    retrieved = retrieval_bundle.get("retrieved") or []
    retrieval_debug = retrieval_bundle.get("retrieval_debug") or {}
    dialogue_debug = retrieval_bundle.get("dialogue_debug") or {}
    _nce_result = retrieval_bundle.get("nce_result")
    if retrieved:
        retrieved_tech = [d for d in retrieved if d.get("source_type") == "technique"]

        if retrieved_tech:
            seen_titles = set()
            tech_lines = []
            for d in retrieved_tech:
                t = d.get("title")
                if not t or t in seen_titles:
                    continue
                seen_titles.add(t)
                body = d.get("text") or state.techniques.get(t, "") or ""
                body = _clamp_plain_text(body, tech_cap_i)
                if not body:
                    continue
                if str(body).lstrip().startswith("**"):
                    tech_lines.append(body)
                else:
                    display = d.get("name") or t
                    tech_lines.append(f"**{display}**: {body}")
            mechanics_block = "\n".join(tech_lines) if tech_lines else "No additional technique constraints loaded."
        else:
            mechanics_block = "No additional technique constraints loaded."
        world_text = _narrator_world_rules_text(state, context)
        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "technique_retrieval",
            "fallback_used": bool(retrieval_debug.get("permission_fallback_inject")),
            "world_rules": "authored_baseline",
        }
    else:
        world_text = _narrator_world_rules_text(state, context)

        if allowed_for_user:
            safe_list = ", ".join(sorted(set(allowed_for_user)))
            mechanics_block = f"Allowed techniques for {user_character_label_for_prompt(context)}: {safe_list}"
        else:
            mechanics_block = "No additional technique constraints loaded."

        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "minimal_deterministic_fallback",
            "fallback_used": True,
            "legacy_removed": True,
            "fallback_world_rules": "baseline_sorted_keys",
            "fallback_allowed_techniques_count": len(set(allowed_for_user)),
        }

    immediate_lore_text = ""
    if _nce_result is not None:
        _nce_debug = dict(getattr(_nce_result, "debug", {}) or {})
        _nce_debug["budget_chars"] = nce_budget_chars
        _nce_debug["budget_tokens"] = nce_budget_tokens
        context["_last_nce_debug"] = _nce_debug
        if getattr(_nce_result, "world_block", "").strip():
            world_text = _nce_result.world_block.strip()
        immediate_lore_text = str(getattr(_nce_result, "immediate_block", "") or "").strip()
        if immediate_lore_text and (world_text or "").strip():
            _wt = re.sub(r"\s+", " ", world_text.strip())
            _il = re.sub(r"\s+", " ", immediate_lore_text.strip())
            if (
                _il in _wt
                or _wt in _il
                or (_il[:120] and _wt.startswith(_il[: min(len(_il), 120)]))
                or (_wt[:120] and _il.startswith(_wt[: min(len(_wt), 120)]))
            ):
                immediate_lore_text = ""
        context["nce_active"] = list(getattr(_nce_result, "next_active", []) or [])
    elif "_last_nce_debug" not in context:
        context["_last_nce_debug"] = {"path": "nce", "reason": "engine_unavailable"}

    _pb_tick("retrieval_ms")
    standalone_world_text = (context.get("standalone_world_context") or "").strip()
    if standalone_world_text:
        world_text = standalone_world_text
    # Standalone / NCE often inject the same setting string into both [1] and
    # <immediate_lore>; keep one copy after the final world_text is settled.
    if immediate_lore_text and (world_text or "").strip():
        _wt = re.sub(r"\s+", " ", world_text.strip()).lower()
        _il = re.sub(r"\s+", " ", immediate_lore_text.strip()).lower()

        def _setting_core(blob: str) -> str:
            out = blob
            for _ in range(4):
                nxt = re.sub(
                    r"^(##\s*(?:immediate|setting)\s*|\[setting\]\s*)",
                    "",
                    out,
                    flags=re.I,
                ).strip(" :#-")
                if nxt == out:
                    break
                out = nxt
            return out

        _il_core = _setting_core(_il)
        _wt_core = _setting_core(_wt)
        if (
            _il in _wt
            or _wt in _il
            or (_il_core and _il_core == _wt_core)
            or (_il_core and _il_core in _wt)
            or (_wt_core and _wt_core in _il)
        ):
            immediate_lore_text = ""

    if wrmc_i is not None and (world_text or "").strip():
        world_text = _clamp_plain_text(world_text, wrmc_i)

    context["_last_dialogue_bank_debug"] = dialogue_debug

    eligible = _eligible_npcs(context)
    defeated = _defeated_npcs(context)
    present = _scene_npcs(context)
    npc_names = [c["name"] for c in eligible if c.get("name")]
    npc_names.sort(key=str.lower)
    defeated_names = [c["name"] for c in defeated if c.get("name")]
    defeated_names.sort(key=str.lower)
    present_names = [c["name"] for c in present if c.get("name")]
    present_names.sort(key=str.lower)
    npc_string = ", ".join(npc_names) if npc_names else "None"
    present_string = ", ".join(present_names) if present_names else "None"
    defeated_note = (
        f" Defeated/incapacitated (present, cannot act or speak): {', '.join(defeated_names)}."
        if defeated_names
        else ""
    )
    solo_scene = not present
    all_npc_down = bool(defeated) and not eligible
    dpr_mode = str(context.get("_dpr_mode") or "").strip().lower()
    social_idle = dpr_mode != "combat" and not (npc_decisions or "").strip()
    if social_idle and present_names:
        from engine.narration_pacing import narration_cast_directives

        cast_act_focus, _ = narration_cast_directives(context)
        act_speak_line = (
            f"SCENE ROSTER (not a speaking checklist): {present_string}.{defeated_note}"
        )
        _roster_focus = (
            f" {cast_act_focus}" if int(turn_count or 0) == 0 else ""
        )
        decision_rule = (
            "2. DECISION: If <user_action> asks go/stay/yes-no or presses to move on, "
            "the NPCs choose in this beat, and the narration shows that choice.\n"
        )
    else:
        act_speak_line = f"ALLOWED TO ACT/SPEAK: {npc_string}"
        if defeated_names:
            act_speak_line += (
                f". PRESENT BUT DEFEATED (cannot act or speak): {', '.join(defeated_names)}"
            )
        _roster_focus = ""
        decision_rule = ""
    critical_directive = (
        "CRITICAL: Every NPC is defeated. Write injury, silence, the room, "
        "or the consequence already in motion.\n"
        if all_npc_down
        else ""
    )
    intent_follow_rule = (
        "2. In <resolved_npc_actions>, BEAT is the want behind the line. Write a new spoken line. "
        "When DO is an aborted mid-motion reset or a NOTE technique gate is present, "
        "show a stumble, a mistimed swing, or an empty miss in ordinary physical words.\n"
    )
    # Solo beats use <solo_scene>. Autonomy is kernel rule 1.
    npc_dialogue_rule = (
        ""
        if solo_scene
        else (
            "1. When <player_dialogue> is present, the spoken reply answers it "
            "or dodges it on that topic.\n"
        )
    )

    from engine.prompt_markup import prompt_xml_block

    _npc_decisions_body = str(npc_decisions or "").strip()
    resolved_block = (
        prompt_xml_block(
            "resolved_npc_actions",
            neutralize_prompt_markup(_npc_decisions_body),
            trailing_newlines=0,
        )
        if _npc_decisions_body
        else ""
    )

    combat_status_text = _build_combat_status_block(context, active_sorted)

    # Set by the referee stage; empty when the world authors no hard rules.
    hard_rules_narrator_block = str(context.get("hard_rules_narrator_block") or "")

    from engine.pins import pin_lines_for_prompt

    pinned_lines = pin_lines_for_prompt(context.get("important"))
    pinned_text = ""
    if pinned_lines:
        pinned_text = (
            "\n<pinned_memory>\n"
            + "\n".join(neutralize_prompt_markup(row) for row in pinned_lines)
            + "\n</pinned_memory>\n"
        )

    world_name = getattr(state, "world_name", "") or ""
    user_cn = user_character_label_for_prompt(context)

    solo_scene_block = ""
    if solo_scene:
        solo_scene_block = (
            f"<solo_scene>\n"
            f"The scene roster has no NPCs yet.\n"
            f"Write the world and the consequence of <user_action>: a knock, a text, an arrival, "
            f"a rumor, a hazard, or a discovery.\n"
            f"{user_cn} continues only through what <user_action> already did.\n"
            f"A named person can appear in third person. Spoken lines wait until they are on the roster.\n"
            f"</solo_scene>\n\n"
        )

    # Example lines are not shown. Models copy their shape. Speech style stays
    # on the character card as a description.
    voice_reference_block = ""
    _omit_voice_in_profiles = True
    for c in active_sorted:
        ensure_state_inventory(c, item_catalog)
    char_names = [c.get("name") for c in active_sorted if c.get("name")]
    name_to_eid = (
        get_entity_ids_by_names(char_names, world_id=world_id_from_context(context))
        if char_names
        else {}
    )
    eid_list = list(name_to_eid.values())
    char_attrs_by_eid = resolve_entity_attributes_for_context(eid_list, context) if eid_list else {}
    char_locations = collect_scene_character_locations(active_sorted, name_to_eid, char_attrs_by_eid)
    try:
        parent_map = get_location_parent_map(world_id=world_id_from_context(context))
    except ValueError:
        parent_map = {}
    session_snapshot_text = build_session_snapshot_text(
        context.get("scene", ""),
        active_sorted,
        char_locations,
        parent_map,
    )
    char_text = "\n\n".join(
        [
            _char_to_narrator_block(
                c,
                turn_count,
                context,
                force_pruned=force_pruned,
                entity_attrs=char_attrs_by_eid.get(name_to_eid.get(c.get("name"))),
                omit_voice_examples=_omit_voice_in_profiles,
            )
            for c in active_sorted
        ]
    )
    _pb_tick("profiles_ms")

    if waterfall is not None:
        waterfall.tier2_used = 0
        context["_last_waterfall_debug"] = waterfall.to_debug()
    else:
        context["_last_waterfall_debug"] = {
            "dialogue_reserved": 0,
            "tier2_dialogue_used": 0,
            "voice_reference_chars": len(voice_reference_block or ""),
        }

    feedback_block = build_style_steering_block(context)

    from engine.turn_history import (
        check_narration_repetition,
        format_role_tagged_history,
        select_pacing_directive,
    )
    from engine.narration_panels.splice import check_narration_chunk_brevity

    from engine.narration_panels.schemas import structured_narration_enabled

    hist = format_role_tagged_history(
        context.get("history") or [],
        player_label=user_cn,
        align_structured=False,
    )

    pacing_directive = ""
    last_narration = _last_narrator_narration_string(context.get("history") or [])
    brevity_hit = bool(last_narration) and check_narration_chunk_brevity(last_narration)
    if check_narration_repetition(context.get("history") or []) or brevity_hit:
        pacing_directive = select_pacing_directive(context)
        context["_force_narration_few_shot"] = True
        if brevity_hit:
            context["_narration_brevity_reprime"] = True
    else:
        context.pop("_force_narration_few_shot", None)
        context.pop("_narration_brevity_reprime", None)
    from engine.story_objects import render_story_objects_block

    story_objects_block = render_story_objects_block(
        context,
        str(user_input or ""),
        current_turn=turn_count if isinstance(turn_count, int) else None,
    )
    kinetic_directive = ""
    if _use_dramatic_protocol(context):
        kinetic_directive = (
            "2. Kinetic prose: never write literal *SOUND/IMPACT* or SI units (m/s, Newtons). "
            "Describe impact sounds and force in sensory language.\n"
        )

    prose_variety_rule = ""
    from engine.narration_pacing import (
        compact_cast_line,
        narration_cast_directives,
        prose_variety_cast_rule,
    )

    cast_act_focus, _cast_variety = narration_cast_directives(context)
    cast_variety_suffix = prose_variety_cast_rule(context)
    if int(turn_count or 0) > 0:
        if _use_dramatic_protocol(context):
            prose_variety_rule = (
                "1c. Vary physical blocking — fresh stage business. "
                f"{cast_act_focus} {cast_variety_suffix}\n"
            )
        elif str(context.get("_dpr_mode") or "").strip().lower() != "combat":
            prose_variety_rule = (
                f"1c. CAST: {cast_act_focus} {cast_variety_suffix}\n"
            )

    regen_directive = ""
    regen_nonce = context.get("_regen_nonce")
    if regen_nonce is not None and str(regen_nonce).strip():
        # Nonce only: pasting a prior take (or listing what not to copy) makes
        # weak models echo it. Variety comes from seed / sampling, not negation.
        regen_directive = f"0b. REGENERATION nonce={regen_nonce}.\n"

    from engine.continuation import (
        continuation_directive_block,
        format_continuation_user_action,
        time_cut_directive_block,
    )

    continuation_directive = ""
    time_cut_directive = (
        time_cut_directive_block()
        if is_continuation_turn(context)
        else time_cut_directive_block(user_input)
    )
    anchor = str(context.get("_continuation_anchor") or "")
    if is_continuation_turn(context):
        continuation_directive = continuation_directive_block(player_name=user_cn)
        user_action_block = format_continuation_user_action(anchor, player_name=user_cn)
    else:
        user_action_block = format_user_action_for_prompt(user_cn, user_input)

    from engine.narration_panels.player_speech import player_engagement_prompt_block

    engagement_input = "" if is_continuation_turn(context) else user_input
    engagement = player_engagement_prompt_block(
        engagement_input,
        context.get("characters"),
        player_name=user_cn,
    ).strip()
    player_engagement_block = f"\n{engagement}\n" if engagement else ""

    from engine.ooc import author_note_prompt_block

    author_block = author_note_prompt_block(context)
    from engine.extensions.host import split_extension_blocks
    from engine.scene_plan import scene_plan_prompt_block

    hist, extension_block = split_extension_blocks(context, hist)
    scene_plan_block = scene_plan_prompt_block(context)
    ooc_note = str(context.get("_player_ooc") or "").strip()
    player_directive_block = ""
    player_directive_rule = ""
    if ooc_note:
        from engine.user_input_segments import _escape_xml_text as _esc_ooc

        player_directive_block = (
            "<player_directive>\n"
            "PRIORITY: Obey this out-of-character instruction from the player. "
            "It is not spoken in-world and must not appear as character dialogue. "
            "Apply it when resolving this turn.\n"
            f"{_esc_ooc(ooc_note)}\n"
            "</player_directive>\n"
        )
        player_directive_rule = (
            "0a. PLAYER_DIRECTIVE: Follow <player_directive> absolutely for this turn "
            "(stronger than NPC initiative or habitual scene habits).\n"
        )

    # An occupancy encounter has already put the arrival on the roster; the
    # narrator is told to dramatize a fact, never to choose who shows up.
    from engine.presence import pending_encounter_directive

    encounter_note = str(pending_encounter_directive(context) or "").strip()
    encounter_block = prompt_xml_block("encounter", encounter_note, trailing_newlines=1)
    encounter_rule = (
        "0b. ENCOUNTER: Characters named in <encounter> are already present this turn. "
        "Introduce them in your narration.\n"
        if encounter_note
        else ""
        )

    site_move_rule = ""
    # Default: no relocation cue this turn (clears a sticky True from a prior beat).
    if isinstance(context, dict):
        context["_narrator_site_move_cued"] = False
    try:
        from engine.session_locks import is_location_locked

        _loc_locked = is_location_locked(context)
    except Exception:
        _loc_locked = True
    if not _loc_locked and not is_continuation_turn(context):
        _soft_site = str(context.get("_soft_travel_label") or "").strip()
        _pending_cue = str(context.get("_pending_site_cue") or "").strip()
        _vague_cued = bool(context.get("_vague_site_move_cued"))
        _established_site = ""
        try:
            from engine.location import turn_establishes_place

            _established_site = str(turn_establishes_place(user_input, context) or "").strip()
        except Exception:
            _established_site = ""
        _vague_travel = bool(
            re.search(
                r"(?ix)\b(?:"
                r"roll(?:s|ed|ing)?\s+toward"
                # Locomotion head-toward — not "tilt my head toward her".
                # Stacked fixed-width lookbehinds (Python re forbids variable-width).
                r"|(?<!my )(?<!his )(?<!her )(?<!your )(?<!their )(?<!our )(?<!the )"
                r"head(?:s|ed|ing)?\s+(?:over|out|to|for|toward|towards)"
                r"|on\s+(?:our|my)\s+way"
                r"|toward(?:s)?\s+the\s+(?:venue|place|club|bar|house)"
                r"|to\s+the\s+venue"
                r"|let'?s\s+go\b"
                r"|we(?:'re|\s+are)\s+going\b"
                r"|drive\s+to|walk\s+to|arrive(?:s|d)?"
                r"|pull(?:s|ed|ing)?\s+up"
                r")\b",
                str(user_input or ""),
            )
        )
        _named_target = ""
        try:
            from engine.location.session import is_named_site_cue

            for candidate in (_soft_site, _established_site, _pending_cue):
                if candidate and is_named_site_cue(candidate, context):
                    _named_target = candidate
                    break
        except Exception:
            _named_target = _soft_site if _soft_site else ""
        if _named_target:
            context["_narrator_site_move_cued"] = True
            site_move_rule = (
                f"0s. SITE MOVE (required): This turn arrives at {_named_target}. "
                f"After the prose, append exactly <scene_update>{_named_target}</scene_update> "
                "on its own line. Python commits the place from that tag.\n"
            )
        elif _vague_travel or _vague_cued or _pending_cue or _established_site:
            context["_narrator_site_move_cued"] = True
            site_move_rule = (
                "0s. SITE MOVE (required): This turn relocates. After the prose, append "
                "<scene_update>Exact site name</scene_update> on its own line "
                "(a named place from the beat — not 'the venue' or 'outside'). "
                "Python commits the place from that tag; prose alone is not enough.\n"
            )

    from engine.director import (
        build_social_stage,
        format_social_stage_block,
        social_stage_enabled,
        social_stage_rule,
    )

    regen = bool(str(regen_nonce or "").strip())
    if not regen:
        # A leftover stage/snapshot from the previous beat must not lock this one.
        context.pop("_social_commitments_snapshot", None)
    if social_stage_enabled(context):
        social_stage = build_social_stage(context, user_input, regen=regen)
        context["_social_stage"] = social_stage
    else:
        social_stage = None
        context.pop("_social_stage", None)
    social_stage_note = format_social_stage_block(
        social_stage if isinstance(social_stage, dict) else None
    )
    social_stage_block = prompt_xml_block(
        "social_stage", social_stage_note, trailing_newlines=1
    )
    social_stage_rule_line = social_stage_rule(
        social_stage if isinstance(social_stage, dict) else None
    )

    active_relations = _build_active_relations_block(context)

    from engine.referenced_entities import build_referenced_entities_block

    referenced_block, referenced_debug = build_referenced_entities_block(
        context, retrieval_plan.get("primary_query") or ""
    )
    context["_last_referenced_entities_debug"] = referenced_debug
    _pb_tick("referenced_entities_ms")

    length_hint = _narration_length_hint(context)
    now_text = build_now_read(
        context,
        place_text=session_snapshot_text,
        characters=active_sorted,
        attrs_by_eid=char_attrs_by_eid,
        name_to_eid=name_to_eid,
    )
    context["_last_injected_state"] = {
        "now": now_text,
        "active_relations": active_relations,
    }
    starting_scenario_block = _starting_scenario_prompt_block(context, turn_count)
    opening_guidance_rule = ""
    if str(context.get("starting_scenario") or "").strip() and int(turn_count or 0) == 0:
        opening_guidance_rule = (
            "0. Continue from <starting_scenario>. Establish the place from <now>.\n"
        )

    _pb_ms["assembly_ms"] = int((time.monotonic() - _pb_last) * 1000)
    _pb_ms["total_ms"] = int((time.monotonic() - _pb_t0) * 1000)
    context["_prompt_build_ms"] = _pb_ms

    tech_rejection = context.pop("_turn_technique_rejection", None)
    tech_rejection_rule = ""
    if isinstance(tech_rejection, dict) and tech_rejection.get("reason"):
        _t_name = str(tech_rejection.get("tech") or "the technique").strip()
        _t_reason = str(tech_rejection.get("reason") or "").strip()
        tech_rejection_rule = (
            f"0a. TECHNIQUE BLOCKED: {_t_reason} Narrate the attempt to use {_t_name} "
            "failing or fizzling; do not land its effect.\n"
        )

    from engine.secrets import narrator_secret_lines

    _regen_active = regen_nonce is not None and str(regen_nonce).strip()
    _compact_social_turn_frame = (
        dpr_mode == "social"
        and not context.get("combat_active")
        and not _use_dramatic_protocol(context)
        and not solo_scene
        and not is_continuation_turn(context)
        and not _regen_active
        and not (npc_decisions or "").strip()
    )
    if _compact_social_turn_frame:
        turn_frame_header = (
            f"{act_speak_line}\n"
            f"{_forbidden_speak_line(user_cn)}"
        )
        turn_frame_rules = (
            f"{player_directive_rule}{encounter_rule}{site_move_rule}"
            f"{social_stage_rule_line}{opening_guidance_rule}{time_cut_directive}"
            f"1. Honor{(' <scene_social_map> and' if str(scene_social_map or '').strip() else '')} <user_action>.\n"
            f"2. {length_hint}\n"
            f"3. {compact_cast_line(context)}\n"
        )
    else:
        turn_frame_header = (
            f"{act_speak_line}{_roster_focus}\n"
            f"{_forbidden_speak_line(user_cn)}"
        )
        _has_rule_2 = bool(
            (npc_decisions and not solo_scene)
            or decision_rule
            or kinetic_directive
        )
        _style_rule_n = "3" if _has_rule_2 else "2"
        turn_frame_rules = (
            f"{player_directive_rule}{encounter_rule}{site_move_rule}"
            f"{social_stage_rule_line}{critical_directive}{opening_guidance_rule}"
            f"{regen_directive}{continuation_directive}{time_cut_directive}{pacing_directive}"
            f"{npc_dialogue_rule}{prose_variety_rule}{decision_rule}"
            f"{intent_follow_rule if (npc_decisions and not solo_scene) else ''}"
            f"{kinetic_directive}"
            f"{_style_rule_n}. {length_hint}\n"
        )

    known_secrets_text = str(narrator_secret_lines(context) or "").strip()
    known_secrets_block = prompt_xml_block("known_secrets", known_secrets_text, trailing_newlines=1)
    from engine.private_knowledge import narrator_private_knowledge

    private_knowledge_block = prompt_xml_block(
        "private_knowledge",
        narrator_private_knowledge(context),
        trailing_newlines=1,
    )

    if _narrator_social_scene(context):
        logic_body = ""
    else:
        logic_body = str(mechanics_block or "").strip()
    _logic_filler = {
        "No additional technique constraints loaded.",
        "No additional technique constraints this turn.",
    }
    if logic_body and logic_body not in _logic_filler:
        logic_constraints_block = prompt_xml_block("logic_constraints", logic_body, trailing_newlines=1)
    else:
        logic_constraints_block = ""

    immediate_lore_block = prompt_xml_block("immediate_lore", immediate_lore_text, trailing_newlines=1)

    now_block = f"<now>\n{now_text}\n</now>\n" if now_text else ""
    offscene_block = prompt_xml_block("offscene_relations", active_relations, trailing_newlines=2)
    social_map_block = prompt_xml_block("scene_social_map", scene_social_map, trailing_newlines=1)
    canon_block = prompt_xml_block("canon", world_text, trailing_newlines=1)
    # World head stays in front so a prefix cache can reuse it. History is
    # append-only. Retrieval, the clock, and the turn frame follow it because
    # those bytes change when the transcript itself does not.
    assembled_prompt = f"""{canon_block}{offscene_block}{known_secrets_block}{private_knowledge_block}
<active_entities>
{char_text}

{social_map_block}{combat_status_text}
</active_entities>
{logic_constraints_block}{pinned_text}<history>
{hist}
</history>

{now_block}{starting_scenario_block}{referenced_block}{memory_block}{recall_block}{immediate_lore_block}{story_objects_block}{feedback_block}<turn_frame>
turn={turn_count}
<user_action>
{user_action_block}
</user_action>
{player_engagement_block}{author_block}{scene_plan_block}{extension_block}{player_directive_block}{hard_rules_narrator_block}{encounter_block}{social_stage_block}
{voice_reference_block}{resolved_block}

{solo_scene_block}{turn_frame_header}{turn_frame_rules}</turn_frame>
"""
    from engine.prompt_budget import estimate_tokens, hard_cap_prompt, narrator_user_char_cap

    raw_cap = max(
        1,
        int(
            (context.get("token_economy") or {}).get("prompt_total_max_chars")
            or getattr(_budget, "prompt_total_max_chars", 24000)
            or 24000
        ),
    )
    prompt_cap = narrator_user_char_cap(raw_cap, str(context.get("system") or ""))
    final_prompt, hard_cap_debug = hard_cap_prompt(assembled_prompt, prompt_cap)
    hard_cap_debug["system_chars"] = len(str(context.get("system") or ""))
    hard_cap_debug["cap_before_system"] = raw_cap
    from engine.prompt_budget import split_narrator_prompt_at_turn_frame

    stable_part, volatile_part, split_dbg = split_narrator_prompt_at_turn_frame(final_prompt)
    context["_narrator_prompt_parts"] = {
        "stable": stable_part,
        "volatile": volatile_part,
        "stable_chars": split_dbg.get("stable_chars", 0),
        "volatile_chars": split_dbg.get("volatile_chars", 0),
        "split": split_dbg,
    }
    hard_cap_debug["prompt_split"] = split_dbg
    hard_cap_debug["estimated_tokens"] = estimate_tokens(final_prompt)
    # System prompt is uncapped (separate request field); report size for hygiene.
    system_text = str(context.get("system") or "")
    hard_cap_debug["system_chars"] = len(system_text)
    hard_cap_debug["system_estimated_tokens"] = estimate_tokens(system_text) if system_text else 0
    pack_dbg = (context.get("token_economy") or {}).get("_context_pack")
    if pack_dbg:
        hard_cap_debug["context_pack"] = pack_dbg
    context["_last_prompt_budget_debug"] = hard_cap_debug
    try:
        from engine.prompt_memory_inspect import attach_prompt_memory_debug

        attach_prompt_memory_debug(context, assembled_prompt=final_prompt)
    except Exception:
        pass
    if waterfall is not None:
        waterfall_debug = dict(context.get("_last_waterfall_debug") or {})
        waterfall_debug["final_prompt"] = dict(hard_cap_debug)
        waterfall_debug["voice_reference_chars"] = len(voice_reference_block or "")
        context["_last_waterfall_debug"] = waterfall_debug
    return final_prompt