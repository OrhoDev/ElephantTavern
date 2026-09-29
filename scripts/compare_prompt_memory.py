#!/usr/bin/env python3
"""Compare narrator short-term memory injection: current caps vs legacy simulation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.context import create_context
from engine.context.prompt_assemble import build_prompt
import engine.context.prompt_system as prompt_system
import engine.model_context as model_context
from engine.model_config import TokenBudgetConfig
from engine.prompt_memory_inspect import apply_legacy_memory_caps, summarize_prompt_memory
from engine.state_manager import StateManager
from engine.turn_history import ingest_narrator_turn, ingest_player_turn


def _fixture_context(*, history_beats: int, history_turns_budget: int):
    sm = StateManager(world_name="standalone")
    hist = []
    for i in range(history_beats):
        hist.append(ingest_player_turn(f"Player line beat {i} " + ("x" * 80)))
        hist.append(
            ingest_narrator_turn(
                f"Narrator beat {i} mentions hardware store and diner plan " + ("y" * 120)
            )
        )
    ctx = create_context(
        state_manager=sm,
        characters=[{"name": "Kim Pine", "character_id": "kim", "state": {}}],
        user_character="kim",
        scene="Truck",
        mode="api",
    )
    ctx["history"] = hist
    ctx["turn_count"] = history_beats
    ctx["token_economy"] = {
        "max_history_turns": history_turns_budget,
        "prompt_total_max_chars": 48000,
        "waterfall_tier1_history_chars": 8000,
        "episodic_snippet_max_chars": 1200,
        "memory_broaden_once": True,
    }
    ctx["max_his_size"] = max(2, history_turns_budget * 2)
    ctx["memory_session_id"] = ""
    return ctx


def _shallow_copy_ctx(ctx: dict) -> dict:
    """Copy prompt-relevant fields; reuse state_manager (not picklable)."""
    out = {k: v for k, v in ctx.items() if k not in ("state_manager", "history", "token_economy")}
    out["state_manager"] = ctx["state_manager"]
    out["history"] = list(ctx.get("history") or [])
    out["token_economy"] = dict(ctx.get("token_economy") or {})
    for key in ("max_his_size", "turn_count", "memory_session_id"):
        if key in ctx:
            out[key] = ctx[key]
    return out


def _run_build(ctx, user_input: str, *, legacy_after_budget: bool = False) -> tuple[str, dict]:
    c = _shallow_copy_ctx(ctx)
    orig_pack = model_context.apply_context_window_pack

    def _pack(ctx_in: dict, **kwargs):
        pack = orig_pack(ctx_in, **kwargs)
        if legacy_after_budget:
            apply_legacy_memory_caps(ctx_in)
        return pack

    model_context.apply_context_window_pack = _pack
    try:
        prompt = build_prompt(c, user_input, "")
    finally:
        model_context.apply_context_window_pack = orig_pack
    summary = summarize_prompt_memory(c, assembled_prompt=prompt)
    return prompt, summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--beats", type=int, default=16, help="Synthetic history beats in fixture")
    ap.add_argument("--history-turns", type=int, default=12, help="Budget history_turns setting")
    ap.add_argument("--user-input", default="Where are we going to the place we agreed on next?")
    ap.add_argument("--json", action="store_true", help="Emit JSON only")
    args = ap.parse_args()

    base = _fixture_context(history_beats=args.beats, history_turns_budget=args.history_turns)

    budget = TokenBudgetConfig(
        history_turns=args.history_turns,
        prompt_total_max_chars=48000,
        waterfall_tier1_history_chars=8000,
        episodic_snippet_max_chars=1200,
    )
    orig_budget = prompt_system._load_budget
    orig_route = model_context.primary_task_route
    prompt_system._load_budget = lambda: budget
    model_context.primary_task_route = lambda task="narrator": ("gemini", "gemini-2.5-flash")
    try:
        _, current = _run_build(base, args.user_input, legacy_after_budget=False)
        _, old = _run_build(base, args.user_input, legacy_after_budget=True)
    finally:
        prompt_system._load_budget = orig_budget
        model_context.primary_task_route = orig_route

    out = {"current_caps": current, "legacy_simulated": old}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print("=== Current (honor budget caps) ===")
        for k, v in current.items():
            print(f"  {k}: {v}")
        print("\n=== Legacy simulated (old row cap + 220 snippet) ===")
        for k, v in old.items():
            print(f"  {k}: {v}")
        print("\nDelta history_block_chars:", current["history_block_chars"] - old["history_block_chars"])
        print(
            "Delta episodic_snippet_max_seen:",
            current["episodic_snippet_max_seen"] - old["episodic_snippet_max_seen"],
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
