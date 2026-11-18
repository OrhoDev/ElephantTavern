"""Optional pre-extract gate: skip full analyst when no durable state change."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional

from engine.analyst.types import _clean_json
from engine.context.runtime import get_analyst_durable_gate_system_prompt

_GATE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "durable_change": {"type": "string", "enum": ["none", "yes"]},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["durable_change", "confidence"],
    "additionalProperties": False,
}

_CONFIDENCE_FLOOR = 0.65


def run_durable_gate(
    message: str,
    context: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[str, Any]:
    """Return durable_change none|yes; fail closed to yes on parse errors."""
    if ask_fn is None:
        return {"durable_change": "yes", "confidence": 0.0, "reason": "no_classifier"}
    try:
        from engine.analyst.context import build_analyst_canonical_frame

        frame = build_analyst_canonical_frame(context)
    except Exception:
        frame = ""
    system = get_analyst_durable_gate_system_prompt()
    prompt = f"{frame}\n\nTurn:\n{message[:6000]}" if frame else f"Turn:\n{message[:6000]}"
    try:
        from engine.model_context import fit_task_user_prompt, task_completion_tokens, plan_context_pack

        pack = plan_context_pack(task="classifier")
        prompt, _ = fit_task_user_prompt(prompt, "classifier", system_text=system)
        response, _, _, _ = ask_fn(
            prompt,
            system,
            temperature=0.0,
            max_tokens=task_completion_tokens("classifier", pack.window_tokens),
            json_schema=_GATE_SCHEMA,
            json_schema_name="analyst_durable_gate",
            json_schema_strict=False,
        )
        raw = json.loads(_clean_json(response))
        if not isinstance(raw, dict):
            raise ValueError("not object")
        decision = str(raw.get("durable_change") or "yes").strip().lower()
        if decision not in ("none", "yes"):
            decision = "yes"
        try:
            conf = float(raw.get("confidence") or 0)
        except (TypeError, ValueError):
            conf = 0.0
        if decision == "none" and conf < _CONFIDENCE_FLOOR:
            decision = "yes"
            reason = "below_confidence_floor"
        else:
            reason = str(raw.get("reason") or "")
        return {"durable_change": decision, "confidence": conf, "reason": reason}
    except Exception as exc:
        return {"durable_change": "yes", "confidence": 0.0, "reason": f"gate_error:{exc}"}
