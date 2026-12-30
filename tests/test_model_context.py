"""Fit prompt packing to small context windows without disabling engine lanes."""

from __future__ import annotations

from engine.model_config import TokenBudgetConfig
from engine.model_context import (
    apply_context_window_pack,
    budget_for_pack,
    context_window_tokens,
    fit_task_user_prompt,
    intent_text_limits,
    is_small_generative_model,
    ollama_num_ctx,
    plan_context_pack,
    referee_lore_char_budget,
    user_prompt_char_budget,
)


def test_small_model_detection_and_light_dialogue_contract():
    assert is_small_generative_model("openai/gpt-oss-20b") is True
    assert is_small_generative_model("llama-3.1-8b-instant") is True
    assert is_small_generative_model("openai/gpt-oss-120b") is False
    assert is_small_generative_model("llama-3.3-70b") is False
    ctx = {"token_economy": {}}
    apply_context_window_pack(ctx, provider="openai", model="acme/story-20b")
    assert ctx["token_economy"]["light_dialogue_contract"] is True
    assert ctx["token_economy"].get("compact_narration_system") is not True


def test_window_hints_prefer_model_over_provider_default():
    assert context_window_tokens("ollama", "phi3:mini") == 4096
    assert context_window_tokens("ollama", "tinyllama") == 2048
    assert context_window_tokens("ollama", "llama3.1:8b") == 8192
    assert context_window_tokens("gemini", "gemini-2.5-flash") == 128000


def test_recorded_small_window_is_not_raised(monkeypatch):
    monkeypatch.setattr(
        "engine.local_state.recorded_context_tokens",
        lambda provider, model: 512,
    )
    assert context_window_tokens("ollama", "llama3.2:3b") == 512
    assert ollama_num_ctx("llama3.2:3b", prompt="hi", system="") == 512
    cap = user_prompt_char_budget(
        512,
        system_text="",
        completion_tokens=64,
        global_char_cap=24000,
    )
    assert cap == (512 - 64 - 256) * 4


def test_user_budget_stays_inside_the_leftover_window():
    """A large system prompt must not inflate the user ceiling past the window."""
    from engine.prompt_budget import estimate_tokens

    system = " ".join(f"tok{i}" for i in range(2800))
    window = 4096
    completion = 384
    cap = user_prompt_char_budget(
        window,
        system_text=system,
        completion_tokens=completion,
        global_char_cap=24000,
    )
    room = window - estimate_tokens(system) - completion - 256
    assert cap >= 1
    assert cap <= max(1, max(0, room) * 4)
    assert cap < 2400


def test_user_budget_never_exceeds_global_and_shrinks_on_4k():
    global_cap = 24000
    wide = user_prompt_char_budget(128000, global_char_cap=global_cap)
    tight = user_prompt_char_budget(4096, system_text="x" * 4800, completion_tokens=384, global_char_cap=global_cap)
    assert wide == global_cap
    assert tight < global_cap
    assert tight >= 2400


def test_small_jobs_and_the_story_ask_for_the_same_window():
    """Ollama loads the model again when the size changes, which took most of a turn without a graphics card."""
    sizes = {ollama_num_ctx("llama3.1:8b", prompt="word " * n, max_tokens=900) for n in (10, 1000, 3000, 9000)}
    assert sizes == {8192}


def test_ollama_num_ctx_uses_window_buckets():
    assert ollama_num_ctx("tinyllama", prompt="hi", system="") == 2048
    huge = ollama_num_ctx("phi3:mini", prompt="x" * 80_000, system="sys")
    assert huge == 4096
    grown = ollama_num_ctx("llama3.1:8b", prompt="word " * 3000, system="s" * 2000)
    assert grown in (4096, 8192)
    assert grown <= 8192


def test_phi3_pack_keeps_every_lane_and_compacts_system():
    ctx = {"token_economy": {"preset": "off"}, "max_his_size": 10}
    pack = apply_context_window_pack(ctx, provider="ollama", model="phi3:mini")
    te = ctx["token_economy"]
    assert pack.applied is True
    assert pack.compact_system is True
    assert te["compact_narration_system"] is True
    assert te.get("skip_validation_llm") is not True
    assert te["memory_top_k"] >= 1
    assert te["rag_top_k"] >= 1
    assert te["max_history_turns"] == 3
    assert pack.prompt_total_max_chars < 24000
    assert te["_context_pack"]["reason"] == "fit_primary_window"


def test_explicit_zero_dialogue_is_not_raised():
    ctx = {
        "token_economy": {
            "dialogue_bank_max_chars": 0,
            "max_history_turns": 2,
        }
    }
    apply_context_window_pack(ctx, provider="ollama", model="llama3.1:8b")
    te = ctx["token_economy"]
    assert te["dialogue_bank_max_chars"] == 0
    assert te["max_history_turns"] == 2
    assert te.get("skip_validation_llm") is not True


def test_explicit_full_system_is_honored_on_8k():
    ctx = {"token_economy": {"compact_narration_system": False}}
    pack = plan_context_pack(ctx, provider="ollama", model="llama3.1:8b")
    assert pack.compact_system is False


def test_gemini_primary_keeps_global_budget():
    pack = plan_context_pack({"token_economy": {}}, provider="gemini", model="gemini-2.5-flash")
    assert pack.compact_system is False
    assert pack.prompt_total_max_chars == 46000
    assert pack.applied is False
    assert pack.reason == "window_holds_global_budget"


def test_budget_for_pack_fits_waterfall_without_killing_shares():
    budget = TokenBudgetConfig()
    pack = plan_context_pack({}, provider="ollama", model="phi3:mini")
    fitted = budget_for_pack(budget, pack)
    assert fitted.prompt_total_max_chars == pack.prompt_total_max_chars
    assert fitted.waterfall_nce_share == budget.waterfall_nce_share
    assert fitted.waterfall_memory_share == budget.waterfall_memory_share
    assert fitted.waterfall_technique_share == budget.waterfall_technique_share
    assert fitted.waterfall_dialogue_chars <= pack.dialogue_chars


def test_repack_after_preset_change_does_not_stick_small_caps():
    ctx = {"token_economy": {"preset": "off"}, "max_his_size": 10}
    apply_context_window_pack(ctx, provider="ollama", model="phi3:mini")
    assert ctx["token_economy"]["max_history_turns"] == 3
    ctx["token_economy"] = {"preset": "off"}
    apply_context_window_pack(ctx, provider="gemini", model="gemini-2.5-flash")
    assert ctx["token_economy"].get("max_history_turns") != 3
    assert ctx["token_economy"].get("compact_narration_system") is not True
    assert ctx["token_economy"]["_context_pack"]["window_tokens"] >= 32000


def test_build_prompt_records_pack_on_small_primary(monkeypatch):
    from engine.context import build_prompt, create_context
    from engine.state_manager import StateManager
    import engine.model_context as mc

    monkeypatch.setattr(mc, "primary_task_route", lambda task="narrator": ("ollama", "phi3:mini"))
    sm = StateManager(world_name="standalone", enable_retriever=False)
    ctx = create_context(
        state_manager=sm,
        characters=[{"name": "Jordan Reed", "is_player": True, "state": {"stats": {}, "inventory": []}}],
        user_character="Jordan Reed",
        scene="Alley",
        mode="api",
    )
    prompt = build_prompt(ctx, "I wait.")
    dbg = ctx.get("_last_prompt_budget_debug") or {}
    assert "context_pack" in dbg
    assert dbg["context_pack"]["model"] == "phi3:mini"
    assert len(prompt) <= dbg["context_pack"]["prompt_total_max_chars"]
    assert "<turn_frame>" in prompt


def test_resolve_token_economy_ignores_preset_names():
    from engine.context.prompt_system import resolve_token_economy, sanitize_token_economy

    te = resolve_token_economy({"system_runtime": {"token_economy": "aggressive"}})
    assert "skip_validation_llm" not in te
    assert "preset" not in te
    te2 = sanitize_token_economy(
        {"preset": "moderate", "skip_validation_llm": True, "rag_max_chars": 800}
    )
    assert te2["rag_max_chars"] == 800
    assert "skip_validation_llm" not in te2
    assert "preset" not in te2


def test_intent_limits_keep_planner_lanes_on_tiny_windows():
    tiny = intent_text_limits(2048)
    wide = intent_text_limits(128000)
    assert tiny["psych"] < wide["psych"]
    assert tiny["history_turns"] >= 2
    assert tiny["goals"] > 0


def test_fit_referee_keeps_user_action_on_tiny_window(monkeypatch):
    import engine.model_context as mc

    monkeypatch.setattr(mc, "primary_task_route", lambda task="narrator": ("ollama", "tinyllama"))
    prompt = ("<world_rules>\n" + ("lore " * 2000) + "\n</world_rules>\nUser Action: I punch the wall")
    capped, dbg = fit_task_user_prompt(prompt, "referee", system_text="You are the referee.")
    assert "User Action: I punch the wall" in capped
    assert len(capped) < len(prompt)
    assert dbg["truncated"] is True
    assert dbg["task"] == "referee"


def test_referee_lore_budget_stays_positive_on_tiny_models(monkeypatch):
    import engine.model_context as mc

    monkeypatch.setattr(mc, "primary_task_route", lambda task="narrator": ("ollama", "tinyllama"))
    assert referee_lore_char_budget() >= 120
    assert referee_lore_char_budget() < 800
