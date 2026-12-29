"""Token budget, waterfall, and prompt-build timing setup."""

import time
from typing import Any, Callable

from engine.context.prompts.assemble_plan import _build_turn_retrieval_plan
from engine.context.prompts.blocks import _build_scene_social_map
from engine.context.prompts.system import (
    _load_budget,
    apply_token_budget,
    cast_for_prompt,
)
from engine.context.roster_labels import _sort_scene_characters


def init_prompt_build_timing() -> tuple[dict[str, float], dict[str, int], Callable[[str], None]]:
    timing = {"t0": time.monotonic(), "last": time.monotonic()}
    _pb_ms: dict[str, int] = {}

    def _pb_tick(label: str) -> None:
        now = time.monotonic()
        _pb_ms[label] = int((now - timing["last"]) * 1000)
        timing["last"] = now

    return timing, _pb_ms, _pb_tick


def prepare_assembly_budget(
    context: dict,
    user_input: str,
    npc_decisions: str,
) -> dict[str, Any]:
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

    state = context["state_manager"]
    try:
        from engine.memory.policy import refresh_memory_embeddings_flag

        was_on = bool(context.get("memory_embeddings_enabled"))
        if refresh_memory_embeddings_flag(context, getattr(state, "config", None)) and not was_on:
            from engine.context.session_lifecycle import embed_missing_turns

            embed_missing_turns(context)
    except Exception:
        pass
    active = cast_for_prompt(context, user_input, int(getattr(_budget, "max_active_entities", 0) or 0))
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

    return {
        "state": state,
        "budget": _budget,
        "te": te,
        "waterfall": waterfall,
        "active_sorted": active_sorted,
        "turn_count": turn_count,
        "scene_social_map": scene_social_map,
        "retrieval_plan": retrieval_plan,
        "forced_nce_ids": forced_nce_ids,
        "muted_nce_ids": muted_nce_ids,
        "wrmc_i": wrmc_i,
        "force_pruned": force_pruned,
        "tech_cap_i": tech_cap_i,
    }