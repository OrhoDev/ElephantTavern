"""RAG, NCE, technique retrieval, and settled world/lore text."""

import re
from typing import Any, Callable

from engine.context.prompts.assemble_plan import _narrator_world_rules_text
from engine.context.prompts.system import _clamp_plain_text
from engine.context.roster_labels import user_character_label_for_prompt


def assemble_retrieval_lanes(
    *,
    context: dict,
    user_input: str,
    state: Any,
    active_sorted: list,
    retrieval_plan: dict,
    te: dict,
    waterfall: Any,
    forced_nce_ids: list,
    muted_nce_ids: list,
    wrmc_i: int | None,
    tech_cap_i: int | None,
    allowed_for_user: list,
    mechanics_block: str,
    pb_tick: Callable[[str], None],
) -> dict[str, Any]:
    retrieval_query = retrieval_plan["primary_query"]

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
    world_text = ""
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

    pb_tick("retrieval_ms")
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

    return {
        "world_text": world_text,
        "immediate_lore_text": immediate_lore_text,
        "mechanics_block": mechanics_block,
    }