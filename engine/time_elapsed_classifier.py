"""LLM gate for ambiguous elapsed-time regex (Tier B). Fail closed on errors."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional

from engine.analyst.types import _clean_json
from engine.context.runtime import get_time_elapsed_classifier_system_prompt

_CONFIDENCE_THRESHOLD = 0.65


def run_time_elapsed_classifier(
    context: Dict[str, Any],
    user_input: str,
    narration: str,
    estimate: Dict[str, Any],
    classifier_ask_fn: Callable,
) -> Dict[str, Any]:
    """Return ``story_time_advanced`` only when the classifier affirms with enough confidence."""
    if classifier_ask_fn is None:
        return {
            "story_time_advanced": False,
            "reason": "no_classifier",
            "confidence": 0.0,
        }
    try:
        from engine.analyst.context import build_analyst_canonical_frame
        from engine.context.roster_labels import user_character_label_for_prompt
        from engine.message_format import prefix_player_content_for_prompt

        frame = build_analyst_canonical_frame(context)
        label = user_character_label_for_prompt(context)
        player = prefix_player_content_for_prompt(str(user_input or "").strip(), label)
        narr = str(narration or "").strip()
        match_sentence = str(estimate.get("match_sentence") or "").strip()
        mins = int(estimate.get("minutes_passed") or 0)
        source = str(estimate.get("source") or "")
        prompt = (
            f"<canonical_frame>\n{frame}\n</canonical_frame>\n\n"
            f"Current turn player:\n{player or '(none)'}\n\n"
            f"Current turn narrator:\n{narr or '(none)'}\n\n"
            f"Regex matched sentence:\n{match_sentence or '(unknown)'}\n\n"
            f"Proposed minutes_passed: {mins}\n"
            f"Regex source label: {source}\n\n"
            "Did story time actually advance in this turn (performed montage/skip), "
            "not a plan, invitation, hypothetical, or future event schedule?"
        )
        system = get_time_elapsed_classifier_system_prompt()
        response, _p, _c, _status = classifier_ask_fn(prompt, system=system)
        data = json.loads(_clean_json(str(response or "")))
        if not isinstance(data, dict):
            raise ValueError("classifier JSON must be an object")
        advanced = bool(data.get("story_time_advanced"))
        try:
            confidence = float(data.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        reason = str(data.get("reason") or "").strip()
        ok = advanced and confidence >= _CONFIDENCE_THRESHOLD
        return {
            "story_time_advanced": ok,
            "confidence": confidence,
            "reason": reason,
            "raw_advanced": advanced,
        }
    except Exception as ex:
        return {
            "story_time_advanced": False,
            "confidence": 0.0,
            "reason": "classifier_error",
            "error": str(ex),
        }
