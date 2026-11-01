"""Optional per-turn NPC reply-shape hints (suggestions only, not rules)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_SHAPES = (
    "short_answer",
    "question_back",
    "refusal_or_pushback",
    "change_subject",
    "physical_beat_low_words",
)


def pick_npc_reply_hint(
    context: Optional[dict],
    *,
    roster: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """Deterministic hint for assemble ``<npc_reply_hint>`` (no enforcement)."""
    ctx = context if isinstance(context, dict) else {}
    turn = int(ctx.get("turn_count") or 0)
    names: List[str] = []
    for row in roster or ctx.get("characters") or []:
        if not isinstance(row, dict) or row.get("is_player"):
            continue
        nm = str(row.get("name") or "").strip()
        if nm and nm not in names:
            names.append(nm)
    focus = names[0] if names else ""
    shape = _SHAPES[(turn + len(focus)) % len(_SHAPES)] if _SHAPES else "short_answer"
    labels = {
        "short_answer": "a short direct answer",
        "question_back": "a question back at the player",
        "refusal_or_pushback": "pushback or refusal without a speech essay",
        "change_subject": "a tangent or change of subject",
        "physical_beat_low_words": "mostly action; little or no speech",
    }
    hint = labels.get(shape, shape)
    block = ""
    if focus:
        block = (
            f"<npc_reply_hint>Focus NPC: {focus}. This beat may lean toward {hint}. "
            f"Suggestion only — not a script.</npc_reply_hint>"
        )
    return {
        "shape": shape,
        "focus": focus,
        "prompt_block": block,
    }
