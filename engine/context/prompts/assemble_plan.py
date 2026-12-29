"""Retrieval plan and small narrator prompt helpers."""

import os
import re

from engine.context.prompts.blocks import _narrator_social_scene
from engine.context.prompts.system import (
    _baseline_world_rules_text,
    _last_narrator_narration_string,
    _norm_world_rule_key,
    social_world_rule_omit_keys,
)


def _narrator_world_rules_text(state, context) -> str:
    rules = getattr(state, "world_rules", None)
    if not rules:
        return ""
    omit = social_world_rule_omit_keys(rules) if _narrator_social_scene(context) else frozenset()
    # The opening is the first <history> row, and a start may have replaced it.
    omit = omit | {_norm_world_rule_key("intro_message")}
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
    from engine.memory.entity_aliases import expand_query_with_entity_aliases
    from engine.story_objects import expand_query_with_aliases

    memory_query = expand_query_with_aliases(memory_query, context)
    memory_query = expand_query_with_entity_aliases(memory_query, context)
    recall_query = " ".join(
        part
        for part in [user_text, npc_text, roster_names, scene_label, *intent_extras]
        if part
    ).strip()
    recall_query = expand_query_with_aliases(recall_query, context)
    recall_query = expand_query_with_entity_aliases(recall_query, context)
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
    return f"Player character (never assign spoken tags or new actions): {user_cn}\n"