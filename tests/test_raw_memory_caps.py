"""Token budget wiring for raw short-term history and episodic snippets."""

from __future__ import annotations

import copy

from engine.context.prompt_system import apply_token_budget
from engine.model_config import TokenBudgetConfig
from engine.model_context import apply_context_window_pack, plan_context_pack
from engine.prompt_budget import measure_tier1_for_waterfall
from engine.prompt_memory_inspect import (
    apply_legacy_memory_caps,
    extract_tag_block,
    summarize_prompt_memory,
    _HISTORY_RE,
)


from engine.turn_history import ingest_narrator_turn, ingest_player_turn


def _history_rows(beats: int) -> list[dict]:
    rows: list[dict] = []
    for i in range(beats):
        rows.append(ingest_player_turn(f"beat {i} " + ("p" * 40)))
        rows.append(
            ingest_narrator_turn(f"beat {i} hardware store plan " + ("n" * 60))
        )
    return rows


def test_apply_token_budget_uses_row_cap_history_turns_times_two(monkeypatch):
    budget = TokenBudgetConfig(history_turns=12, episodic_snippet_max_chars=900)
    monkeypatch.setattr(
        "engine.context.prompt_system._load_budget",
        lambda: budget,
    )
    ctx = {"history": _history_rows(20), "token_economy": {}}
    apply_token_budget(ctx)
    assert ctx["max_his_size"] == 24
    # 40 rows over a 24-row cap: one epoch keeps about half, not a 1-row slide.
    assert len(ctx["history"]) == 12
    assert ctx["history"][0]["content"].startswith("beat 14 ")
    assert ctx["token_economy"]["max_history_turns"] == 12
    assert ctx["token_economy"]["episodic_snippet_max_chars"] == 900


def test_waterfall_tier1_not_stuck_at_four_turns():
    hist = _history_rows(16)
    four = measure_tier1_for_waterfall(
        ["scene"],
        hist,
        max_history_turns=4,
        max_history_chars=50_000,
    )
    twelve = measure_tier1_for_waterfall(
        ["scene"],
        hist,
        max_history_turns=12,
        max_history_chars=50_000,
    )
    assert twelve > four


def test_large_window_pack_keeps_twelve_history_turns(monkeypatch):
    budget = TokenBudgetConfig(history_turns=12, prompt_total_max_chars=48000)
    monkeypatch.setattr("engine.model_config.load_budget_config", lambda: budget)
    ctx = {
        "token_economy": {
            "max_history_turns": 12,
            "prompt_total_max_chars": 48000,
        },
        "max_his_size": 24,
        "history": _history_rows(24),
    }
    pack = plan_context_pack(ctx, provider="gemini", model="gemini-2.5-flash")
    assert pack.history_turns == 12
    apply_context_window_pack(ctx, provider="gemini", model="gemini-2.5-flash", global_char_cap=48000)
    assert ctx["max_his_size"] == 24
    assert ctx["token_economy"]["prompt_total_max_chars"] >= 48000


def test_small_window_pack_clamps_history(monkeypatch):
    ctx = {"token_economy": {"max_history_turns": 12}, "max_his_size": 24}
    apply_context_window_pack(ctx, provider="ollama", model="phi3:mini")
    assert ctx["token_economy"]["max_history_turns"] <= 4
    assert ctx["max_his_size"] <= 8


def test_build_prompt_history_honors_twelve_turn_budget(monkeypatch):
    from engine.context import build_prompt, create_context
    from engine.state_manager import StateManager
    import engine.model_context as mc

    budget = TokenBudgetConfig(
        history_turns=12,
        prompt_total_max_chars=60000,
        waterfall_tier1_history_chars=8000,
        episodic_snippet_max_chars=1200,
    )
    monkeypatch.setattr("engine.context.prompt_system._load_budget", lambda: budget)
    monkeypatch.setattr(mc, "primary_task_route", lambda task="narrator": ("gemini", "gemini-2.5-flash"))

    sm = StateManager(world_name="standalone", enable_retriever=False)
    ctx = create_context(
        state_manager=sm,
        characters=[{"name": "Ren Carver", "character_id": "kim", "state": {"stats": {}, "inventory": []}}],
        user_character="Ren Carver",
        scene="Truck",
        mode="api",
    )
    ctx["history"] = _history_rows(12)
    ctx["turn_count"] = 12
    prompt = build_prompt(ctx, "Where did we agree to stop next?")
    summary = summarize_prompt_memory(ctx, assembled_prompt=prompt)
    hist_block = extract_tag_block(prompt, _HISTORY_RE)
    assert summary["max_his_size_rows"] == 24
    assert "beat 0" in hist_block
    assert "beat 11" in hist_block
    assert ctx.get("_last_prompt_memory_debug") is not None


def test_legacy_simulation_shrinks_history(monkeypatch):
    budget = TokenBudgetConfig(history_turns=12)
    monkeypatch.setattr("engine.context.prompt_system._load_budget", lambda: budget)
    ctx = {"history": _history_rows(16), "token_economy": {"max_history_turns": 12}}
    apply_token_budget(ctx)
    legacy = copy.deepcopy(ctx)
    apply_legacy_memory_caps(legacy)
    assert legacy["max_his_size"] == 12
    assert len(legacy["history"]) == 12
    assert legacy["token_economy"]["episodic_snippet_max_chars"] == 220
