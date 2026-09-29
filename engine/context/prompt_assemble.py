"""Narrator prompt assembly (`build_prompt`)."""

import re
import time

from engine.context.prompt_blocks import (
    _build_active_relations_block,
    _build_combat_status_block,
    _build_deterministic_state_block,
    _build_scene_social_map,
    _char_to_narrator_block,
    chrono_prompt_block as _chrono_prompt_block,
    global_inventory_prompt_block as _global_inventory_prompt_block,
    history_window_turn_numbers,
    strip_injectable_history_overlap,
    _visible_history_beat_count,
    narration_length_hint as _narration_length_hint,
    session_atmosphere_block as _session_atmosphere_block,
)
from engine.context.prompt_system import (
    ENGINE_USER_PROMPT_FORMAT,
    _baseline_world_rules_text,
    _clamp_plain_text,
    _last_narrator_narration_string,
    _load_budget,
    _starting_scenario_prompt_block,
    _use_dramatic_protocol,
    apply_token_budget,
)
from engine.context.roster_labels import (
    _defeated_npcs,
    _dialogue_bank_active_ids,
    _eligible_npcs,
    _scene_npcs,
    _sort_scene_characters,
    character_matches_user_token,
    get_active_character,
    user_character_label_for_prompt,
)
from engine.inventory import ensure_state_inventory
from engine.location_context import (
    build_session_snapshot_text,
    collect_scene_character_locations,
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
from engine.session_store import (
    recent_bad_feedback_notes,
    recent_good_feedback_excerpts,
)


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
        from engine.location_context import scene_display_from_context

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
    recall_query = " ".join(
        part
        for part in [user_text, npc_text, roster_names, scene_label, *intent_extras]
        if part
    ).strip()
    nce_extras = [t for t in [user_text, npc_text, roster_names, *intent_extras] if t]
    return {
        "primary_query": primary_query,
        "recall_query": recall_query or primary_query,
        "memory_query": memory_query or primary_query,
        "nce_extras": nce_extras,
        "intent_extras": intent_extras,
    }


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
            waterfall = allocate(
                WaterfallSettings.from_token_budget(_budget),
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

    _uc_token = context.get("user_character") or ""
    scene_npcs = []
    for c in active_sorted:
        if character_matches_user_token(c, _uc_token):
            continue
        scene_npcs.append(c)
    active_npc_ids = _dialogue_bank_active_ids(scene_npcs, getattr(state, "characters", None))
    dpr_mode = str(context.get("_dpr_mode") or "").strip().lower()
    if not dpr_mode:
        dpr_mode = "combat" if context.get("combat_active") or context.get("_combat_technique_turn") else "social"
    inferred_state = "combat" if dpr_mode == "combat" else "downtime"
    selected_tier = "tier2" if dpr_mode == "combat" else "tier3"

    _dialogue_economy = dict(te or {})
    _existing_dlg_cap = _dialogue_economy.get("dialogue_bank_max_chars")
    _fallback_dlg_cap = int(_existing_dlg_cap) if _existing_dlg_cap is not None else 600
    _wf_dlg_cap = _fallback_dlg_cap
    if waterfall is not None and getattr(waterfall, "dialogue_reserved", None) is not None:
        _wf_dlg_cap = int(getattr(waterfall, "dialogue_reserved"))
    if _existing_dlg_cap is None or int(_existing_dlg_cap) > _wf_dlg_cap:
        _dialogue_economy["dialogue_bank_max_chars"] = _wf_dlg_cap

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

        _mem_hits = retrieve_memory_context(
            query=_mem_query,
            session_id=_mem_sid_int,
            active_entity_names=_active_names,
            limit_per_source=_mem_k_i,
            total_limit=max(_mem_k_i, 5),
            include_graph=False,
            config=_mem_cfg,
            current_turn=_mem_turn,
            out_debug=_mem_lane_dbg,
            scene_names=_scene_names,
            session_scope=_mem_scope or None,
            exclude_turn_nos=_hist_exclude,
        )
        _mem_lane_dbg["lineage_segments"] = len(_mem_scope)

        _injectable = filter_episodic_hits_for_prompt(_mem_hits)
        if te.get("memory_broaden_once") and not _injectable:
            _broad_q = broaden_memory_query(retrieval_plan)
            if _broad_q and _broad_q != str(_mem_query or "").strip():
                _hit_count_before = len(_mem_hits)
                _second_dbg: dict = {}
                _second = retrieve_memory_context(
                    query=_broad_q,
                    session_id=_mem_sid_int,
                    active_entity_names=_active_names,
                    limit_per_source=_mem_k_i,
                    total_limit=max(_mem_k_i, 5),
                    include_graph=False,
                    config=_mem_cfg,
                    current_turn=_mem_turn,
                    out_debug=_second_dbg,
                    scene_names=_scene_names,
                    session_scope=_mem_scope or None,
                    exclude_turn_nos=_hist_exclude,
                )
                _second_dbg["lineage_segments"] = len(_mem_scope)
                _second_injectable = filter_episodic_hits_for_prompt(_second)
                _mem_broaden_dbg = {
                    "broadened": True,
                    "broaden_reason": "empty_after_filter",
                    "query_preview_before": str(_mem_query or "")[:160],
                    "query_preview_after": str(_broad_q or "")[:160],
                    "hit_count_before": _hit_count_before,
                }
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
        _epi_lines = [
            f"- Turn {turn_no}: {neutralize_prompt_markup(_injectable[turn_no]['content'][:_snippet_cap])}"
            for turn_no in sorted(_injectable.keys())
        ]
        memory_block = "<memory_context>\n[EPISODIC]\n" + "\n".join(_epi_lines) + "\n</memory_context>\n"
    else:
        memory_block = ""

    _mem_char_cap = te.get("memory_context_max_chars")
    if _mem_char_cap is not None and (memory_block or "").strip():
        memory_block = _clamp_plain_text(memory_block, int(_mem_char_cap))

    mech_proc_extra = ""
    mem_dbg = {
        "mode": _mem_lane_dbg.get("mode") or "rrf",
        "session_id": _mem_session,
        "query_preview": str(
            (_mem_broaden_dbg.get("query_preview_after") if _mem_broaden_dbg.get("broadened") else None)
            or retrieval_plan.get("memory_query")
            or ""
        )[:160],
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
    _visible_history_beats = _visible_history_beat_count(context)
    # Gate session recall: only when episodic is empty and short history tail.
    if (
        _mem_session
        and recall_limit > 0
        and len(_injectable) < 1
        and _visible_history_beats < 3
    ):
        from engine.memory.retrieval import recall_hits_for_prompt
        # Look up on the prompts barrel so runtime's patch bridge still applies.
        from engine.context.prompts import search_session_turns

        _recall_skip = set(_injectable.keys()) | set(_hist_exclude)
        _recall_dbg: dict = {}
        recall_hits = recall_hits_for_prompt(
            _mem_session,
            retrieval_plan["recall_query"],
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
            "query_preview": str(retrieval_plan.get("recall_query") or "")[:160],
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
            "query_preview": str(retrieval_plan.get("recall_query") or "")[:160],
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
    if hasattr(state, "run_retrieval_bundle"):
        try:
            retrieval_bundle = state.run_retrieval_bundle(
                query_text=retrieval_query,
                allowed_techniques=allowed_for_user,
                rag_top_k=int(rag_k) if rag_k is not None else None,
                rag_max_chars=int(rag_mc) if rag_mc is not None else None,
                active_ids=active_npc_ids,
                dialogue_state=inferred_state,
                dialogue_tier=selected_tier,
                dialogue_economy=_dialogue_economy,
                history=context.get("history") or [],
                scene=context.get("scene") or "",
                extras=retrieval_plan["nce_extras"],
                active_state=context.get("nce_active") or [],
                nce_budget_tokens=nce_budget_tokens,
                forced_entry_ids=forced_nce_ids or None,
                muted_entry_ids=muted_nce_ids or None,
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
            ),
            "exchanges": _lane(
                "select_dialogue_exchanges",
                [],
                active_ids=active_npc_ids,
                state=inferred_state,
                tier=selected_tier,
                query_text=retrieval_query,
                economy=_dialogue_economy,
            ),
            "dialogue_debug": _lane("get_dialogue_bank_debug", {}),
        }

    retrieved = retrieval_bundle.get("retrieved") or []
    retrieval_debug = retrieval_bundle.get("retrieval_debug") or {}
    exchanges = retrieval_bundle.get("exchanges") or []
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
        world_text = (
            _baseline_world_rules_text(state) if state.world_rules else "No world-rule context loaded."
        )
        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "technique_retrieval",
            "fallback_used": bool(retrieval_debug.get("permission_fallback_inject")),
            "world_rules": "authored_baseline",
        }
    else:
        world_text = (
            _baseline_world_rules_text(state) if state.world_rules else "No world-rule context loaded."
        )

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
        act_speak_line = (
            f"SCENE ROSTER (not a speaking checklist): {present_string}.{defeated_note} "
            "Focus on 1–2 characters engaged by <user_action>; others may stay idle/unmentioned (LAW_7)."
        )
        decision_rule = (
            "1d. DECISION: If <user_action> asks go/stay/yes-no or presses to move on, "
            "NPCs choose this tick and narration starts the consequence — no clock/Scott deferral.\n"
        )
    else:
        act_speak_line = f"ALLOWED TO ACT/SPEAK: {npc_string}"
        if defeated_names:
            act_speak_line += (
                f". PRESENT BUT DEFEATED (cannot act or speak): {', '.join(defeated_names)}"
            )
        decision_rule = ""
    critical_directive = (
        "CRITICAL: Every NPC is DEFEATED this turn. Write NO NPC dialogue and NO voluntary NPC actions - only injury, silence, environment, or the player's consequences.\n"
        if all_npc_down
        else ""
    )
    intent_follow_rule = (
        "2. Execute <resolved_npc_actions>: DO / BEAT / AT. "
        "Write spoken lines yourself from <voice_reference> (BEAT is intent, not quotes). "
        "If DO is an aborted mid-motion reset (or NOTE technique gate is present), "
        "narrate only a physical stumble, mistimed swing, or empty miss — "
        "no named techniques, no 'not in repertoire / undefined move' meta, "
        "no catalog ids, and do not invent what technique they meant to use."
    )
    npc_dialogue_rule = (
        # Turn-frame reinforcement when solo_scene is detected; kernel also has an "alone" rule in library.yaml.
        "1. SOLO SCENE: no quoted dialogue; third-person only. Do not invent speaking NPCs.\n"
        if solo_scene
        else (
            "1. NPC lines respond to <user_action>, <scene_social_map>, and psychology — enemies stay in character.\n"
            "1b. Match cadence from <voice_reference> when present; write NEW lines (samples are guides, not a teleprompter).\n"
            "1c. Audibility: NPCs hear only <player_dialogue>. Do not quote, answer, or push back on "
            "<player_thought>, <player_narration>, or non-dialogue beats unless the player also said it aloud.\n"
        )
    )

    resolved_block = (
        f"""<resolved_npc_actions>\n{neutralize_prompt_markup(npc_decisions)}\n</resolved_npc_actions>"""
        if npc_decisions
        else ""
    )

    combat_status_text = _build_combat_status_block(context, active_sorted)

    # Set by the referee stage; empty when the world authors no hard rules.
    hard_rules_narrator_block = str(context.get("hard_rules_narrator_block") or "")

    pinned_text = ""
    if context["important"]:
        pinned_text = (
            "\n<pinned_memory>\n"
            + "\n".join(neutralize_prompt_markup(row) for row in context["important"])
            + "\n</pinned_memory>\n"
        )

    world_name = getattr(state, "world_name", "") or ""
    user_cn = user_character_label_for_prompt(context)

    solo_scene_block = ""
    if solo_scene:
        solo_scene_block = (
            f"<solo_scene>\n"
            f"NO NPCs are in the scene roster. You are the narrator only.\n"
            f"- Write third-person prose only; do NOT use quotation marks for any speech.\n"
            f"- Do NOT invent speaking NPCs or put words in {user_cn}'s mouth.\n"
            f"- Advance via environment, memory, sensation, distant unquoted sounds, or consequences of the player's action.\n"
            f"- If someone must appear, describe them without quoted dialogue until they are added to the roster.\n"
            f"</solo_scene>\n\n"
        )

    from engine.authoring import build_npc_voice_reference_block

    scene_npcs_for_voice = [
        c for c in active_sorted
        if not character_matches_user_token(c, context.get("user_character") or "")
        and c not in defeated
    ]
    voice_reference_block = build_npc_voice_reference_block(
        scene_npcs_for_voice,
        user=user_cn,
        world=world_name,
    )
    _omit_voice_in_profiles = bool((voice_reference_block or "").strip())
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

    # Prefer card voice samples over dialogue-bank ensemble when both would dump.
    ensemble_block = ""
    if exchanges and not (voice_reference_block or "").strip():
        rendered = []
        for ex in exchanges:
            lines = "\n".join(
                [
                    f"{neutralize_prompt_markup(ln.get('speaker'))}: \"{neutralize_prompt_markup(ln.get('text'))}\""
                    for ln in ex.get("lines", [])
                ]
            )
            rendered.append(
                f"[Exchange {ex.get('id')} | participants: {', '.join(ex.get('participants', []))} | state: {ex.get('state')} | tier: {ex.get('tier')}]\n{lines}"
            )
        ensemble_block = (
            "<ensemble_examples>\n"
            "STYLE REFERENCE ONLY. Preserve interaction dynamics; do not copy lines verbatim.\n\n"
            + "\n\n".join(rendered)
            + "\n</ensemble_examples>\n"
        )
    if waterfall is not None:
        waterfall.tier2_used = len(ensemble_block)
        context["_last_waterfall_debug"] = waterfall.to_debug()
    else:
        context["_last_waterfall_debug"] = {
            "dialogue_reserved": _wf_dlg_cap,
            "tier2_dialogue_used": len(ensemble_block),
            "voice_reference_chars": len(voice_reference_block or ""),
        }

    # Feedback excerpts are stored narration replayed back into the prompt.
    good_lines = [neutralize_prompt_markup(x) for x in recent_good_feedback_excerpts(world_name, limit=3)]
    bad_lines = [neutralize_prompt_markup(x) for x in recent_bad_feedback_notes(world_name, limit=2)]
    feedback_block = ""
    if good_lines or bad_lines:
        fb_chunks = []
        if good_lines:
            fb_chunks.append(
                "PLAYER-LIKED SNIPPETS (match energy and voice; do not copy verbatim):\n" + "\n---\n".join(good_lines)
            )
        if bad_lines:
            fb_chunks.append(
                "PLAYER-DISLIKED PATTERNS (avoid):\n" + "\n---\n".join(bad_lines)
            )
        feedback_block = "<player_feedback>\n" + "\n\n".join(fb_chunks) + "\n</player_feedback>\n\n"

    # Stable prefix first; volatile tail last (prompt cache).
    manifest = f"""<context_manifest>
format={ENGINE_USER_PROMPT_FORMAT}
world={world_name}
user_character={user_cn}
</context_manifest>

"""

    from engine.turn_history import (
        check_narration_repetition,
        format_role_tagged_history,
        select_pacing_directive,
    )
    from engine.narration_panels.splice import check_narration_chunk_brevity

    hist = format_role_tagged_history(
        context.get("history") or [],
        max_entries=context["max_his_size"],
        player_label=user_cn,
    )

    pacing_directive = ""
    last_narration = _last_narrator_narration_string(context.get("history") or [])
    brevity_hit = bool(last_narration) and check_narration_chunk_brevity(last_narration)
    if check_narration_repetition(context.get("history") or []) or brevity_hit:
        context["_force_narration_few_shot"] = True
        pacing_directive = select_pacing_directive(context)
        if brevity_hit:
            context["_narration_brevity_reprime"] = True
    else:
        context.pop("_force_narration_few_shot", None)
        context.pop("_narration_brevity_reprime", None)
    chrono_block = _chrono_prompt_block(context, user_input, npc_decisions)
    global_inv_block = _global_inventory_prompt_block(context)
    rp_style = str(context.get("rp_style") or "balanced").strip().lower()
    systems = context.get("systems") or {}
    if _use_dramatic_protocol(context):
        style_hint = (
            "Kinetic beats in prose: felt force, speed, and cursed-energy flavor - no SI units or "
            "SOUND/IMPACT placeholders. Mechanics are disabled; resolve action dramatically, not statistically."
        )
    elif systems.get("techniques", True) is False and systems.get("inventory", True) is False:
        style_hint = "Use social/emotional continuity first. Mechanics are disabled unless explicitly enabled."
    else:
        style_hint = "Balance narrative flow with mechanics when relevant."

    kinetic_directive = ""
    if _use_dramatic_protocol(context):
        kinetic_directive = (
            "10. Kinetic prose: never write literal *SOUND/IMPACT* or SI units (m/s, Newtons). "
            "Describe impact sounds and force in sensory language.\n"
        )

    prose_variety_rule = ""
    if _use_dramatic_protocol(context):
        prose_variety_rule = (
            "1c. Vary physical blocking every turn — do NOT copy sighs, posture, sweater, drumstick, "
            "or counter-lean beats verbatim from <history>. Match voice from <voice_reference> with fresh stage business. "
            "Focus on 1–2 speakers; idle roster NPCs may stay unmentioned (LAW_7).\n"
        )
    elif str(context.get("_dpr_mode") or "").strip().lower() != "combat":
        prose_variety_rule = (
            "1c. PROGRESSION: Do not repeat physical descriptions, room layouts, weather, clothing, "
            "or clock/floorboard filler from <history>. Advance the beat: answer <user_action>, "
            "change who speaks, or move a decision. Focus on 1–2 speakers; other roster NPCs may "
            "stay idle/unmentioned (LAW_7). Active speakers: at most two sentences each unless interrupted.\n"
        )

    regen_directive = ""
    regen_nonce = context.get("_regen_nonce")
    if regen_nonce is not None and str(regen_nonce).strip():
        avoid = context.get("_regen_avoid_drafts")
        avoid_lines = []
        if isinstance(avoid, list):
            for snippet in avoid[-1:]:
                s = " ".join(str(snippet or "").split()).strip()
                if s:
                    avoid_lines.append(f"  {s}")
        avoid_block = ""
        if avoid_lines:
            avoid_block = (
                "Previous take of THIS SAME turn (do not reuse its blocking, "
                "openings, props, or dialogue wording):\n"
                + "\n".join(avoid_lines)
                + "\n"
            )
        regen_directive = (
            f"0b. REGENERATION nonce={regen_nonce}: Produce a materially different narration — "
            "new physical blocking, different sentence openings, different prop/gesture focus, "
            "and different dialogue wording. Keep scene facts; change the beat and which "
            "characters speak (LAW_7 — do not roll-call every roster NPC).\n"
            f"{avoid_block}"
        )

    from engine.continuation import (
        continuation_directive_block,
        format_continuation_user_action,
        is_continuation_turn,
        time_cut_directive_block,
    )

    continuation_directive = ""
    time_cut_directive = ""
    anchor = str(context.get("_continuation_anchor") or "")
    if is_continuation_turn(context):
        continuation_directive = continuation_directive_block(player_name=user_cn)
        user_action_block = format_continuation_user_action(anchor, player_name=user_cn)
    else:
        user_action_block = format_user_action_for_prompt(user_cn, user_input)
        time_cut_directive = time_cut_directive_block()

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
    from engine.combat_state.encounter import pending_encounter_directive

    encounter_note = pending_encounter_directive(context)
    encounter_block = f"<encounter>\n{encounter_note}\n</encounter>\n" if encounter_note else ""
    encounter_rule = (
        "0b. ENCOUNTER: Write the arrival named in <encounter> this turn. "
        "Introduce only those characters.\n"
        if encounter_note
        else ""
        )

    _slim_entity_state = (
        int(turn_count or 0) > 0
        and dpr_mode == "social"
        and not context.get("combat_active")
    )
    deterministic_state = _build_deterministic_state_block(
        context, slim_for_narrator=_slim_entity_state
    )
    active_relations = _build_active_relations_block(context)

    from engine.referenced_entities import build_referenced_entities_block

    referenced_block, referenced_debug = build_referenced_entities_block(
        context, retrieval_plan.get("primary_query") or ""
    )
    context["_last_referenced_entities_debug"] = referenced_debug
    _pb_tick("referenced_entities_ms")

    context["_last_injected_state"] = {
        "deterministic_state": deterministic_state,
        "active_relations": active_relations
    }
    atmosphere_block = _session_atmosphere_block(context)
    length_hint = _narration_length_hint(context)
    carried_items_detail = ""
    starting_scenario_block = _starting_scenario_prompt_block(context, turn_count)
    opening_guidance_rule = ""
    if str(context.get("starting_scenario") or "").strip() and int(turn_count or 0) == 0:
        opening_guidance_rule = (
            "0. The session already opened with <starting_scenario>; continue from it. "
            "Do not reprint that opening. Establish CURRENT LOCATION from <session_snapshot>.\n"
        )

    _pb_ms["assembly_ms"] = int((time.monotonic() - _pb_last) * 1000)
    _pb_ms["total_ms"] = int((time.monotonic() - _pb_t0) * 1000)
    context["_prompt_build_ms"] = _pb_ms

    from engine.narration_panels.schemas import structured_narration_enabled
    from engine.secrets import narrator_secret_lines

    if structured_narration_enabled(context):
        output_start_line = (
            "Reply with the JSON object only: narration prose with [[Dn:Speaker]] markers "
            "plus one matching dialogue row per marker — no fences, no XML tags."
        )
    else:
        output_start_line = "Start immediately with story prose — no XML tags."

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
            f"FORBIDDEN TO ACT/SPEAK: {user_cn}\n"
        )
        turn_frame_rules = (
            f"{player_directive_rule}{encounter_rule}{opening_guidance_rule}{time_cut_directive}"
            "1. Match <voice_reference>; honor <scene_social_map> and <user_action>.\n"
            f"2. Style: {style_hint}. {length_hint}\n"
            f"{output_start_line}\n"
        )
    else:
        turn_frame_header = (
            f"{act_speak_line}\n"
            f"FORBIDDEN TO ACT/SPEAK: {user_cn}\n"
            f"0. PLAYER COMMIT: kernel LAW 1 — <user_action> is already committed; "
            f"narrate NPC reaction, environment, and consequences only (never write as {user_cn}).\n\n"
        )
        turn_frame_rules = (
            f"{player_directive_rule}{encounter_rule}{critical_directive}{opening_guidance_rule}"
            f"{regen_directive}{continuation_directive}{time_cut_directive}{pacing_directive}"
            f"{npc_dialogue_rule}{decision_rule}{prose_variety_rule}"
            f"{intent_follow_rule if (npc_decisions and not solo_scene) else ''}"
            "3. Gear lock: Inventory/Appearance props only (no invented carried items; history loses to Inventory).\n"
            f"4. Style: {style_hint}. {length_hint}\n"
            f"{kinetic_directive}"
            f"{output_start_line}\n"
        )

    known_secrets_text = narrator_secret_lines(context)
    known_secrets_block = (
        f"<known_secrets>\n{known_secrets_text}\n</known_secrets>\n"
        if known_secrets_text
        else ""
    )

    logic_body = str(mechanics_block or "").strip()
    _logic_filler = {
        "No additional technique constraints loaded.",
        "No additional technique constraints this turn.",
    }
    if logic_body and logic_body not in _logic_filler:
        logic_constraints_block = f"<logic_constraints>\n{logic_body}\n</logic_constraints>\n"
    else:
        logic_constraints_block = ""

    assembled_prompt = f"""{manifest}[1] STATIC WORLD STATE (KV-cached)
{world_text}

[2] DYNAMIC ENTITY STATE
{deterministic_state}

[3] ACTIVE RELATIONS
{active_relations}
{known_secrets_block}
<active_entities>
{char_text}

<scene_social_map>
{scene_social_map}
</scene_social_map>

{combat_status_text}
</active_entities>
{referenced_block}
{logic_constraints_block}{memory_block}{recall_block}{(f"<immediate_lore>{chr(10)}{immediate_lore_text}{chr(10)}</immediate_lore>{chr(10)}" if immediate_lore_text else "")}{starting_scenario_block}<session_snapshot>
{session_snapshot_text}
</session_snapshot>
{atmosphere_block}{chrono_block}{global_inv_block}{carried_items_detail}
{feedback_block}{pinned_text}
<history>
{hist}
</history>

<turn_frame>
turn={turn_count}
rp_style={rp_style}
<user_action>
{user_action_block}
</user_action>
{player_directive_block}{hard_rules_narrator_block}{encounter_block}
{voice_reference_block}{resolved_block}{ensemble_block}

{solo_scene_block}[DIRECTIVE: RESOLVE STATE]
{turn_frame_header}{turn_frame_rules}</turn_frame>
"""
    from engine.prompt_budget import estimate_tokens, hard_cap_prompt

    prompt_cap = max(
        1,
        int(
            (context.get("token_economy") or {}).get("prompt_total_max_chars")
            or getattr(_budget, "prompt_total_max_chars", 24000)
            or 24000
        ),
    )
    final_prompt, hard_cap_debug = hard_cap_prompt(assembled_prompt, prompt_cap)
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