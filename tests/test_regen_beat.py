"""Same-turn regen: alternate beat in the volatile tail, hotter temperature, new seed."""

from __future__ import annotations

import copy

from engine.context import build_prompt, create_context
from engine.narration_panels.pacing import (
    NARRATION_REGEN_TEMP_CEILING,
    NARRATION_TEMP_CEILING,
)
from engine.narration_panels.regen_variety import (
    REGEN_BEAT_LINE,
    REGEN_BEAT_THRESHOLD,
    apply_regen_draw,
    regen_draw_params,
    select_regen_beat,
)
from engine.prompt_budget import split_narrator_prompt_at_turn_frame
from engine.state_manager import StateManager

_USER = "I ask Mira to open the gate."
_BASE_TEMP = 0.75
_BASE_SEED = 4242


def _clone_ctx(ctx: dict) -> dict:
    state_manager = ctx["state_manager"]
    cloned = copy.deepcopy({key: value for key, value in ctx.items() if key != "state_manager"})
    cloned["state_manager"] = state_manager
    return cloned


def _same_turn_context() -> dict:
    state_manager = StateManager(world_name="standalone", enable_retriever=False)
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "appearance": "Travel cloak, mud-caked boots.",
        "personality": "Practical.",
        "goals": ["cross the gate"],
        "speech_style": "Short sentences.",
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100}},
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "appearance": "Scout leathers.",
        "personality": "Careful scout.",
        "goals": ["keep the gate quiet"],
        "speech_style": "Low voice, clipped.",
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 90, "max_energy": 100}},
    }
    ctx = create_context(
        state_manager=state_manager,
        characters=[player, mira],
        user_character="jordan_reed",
        scene="Crossing Gate",
        mode="api",
        starting_scenario="Ash drifts over the crossing.",
    )
    ctx["characters"] = [player, mira]
    ctx["turn_count"] = 3
    ctx["_dpr_mode"] = "social"
    ctx["combat_active"] = False
    ctx["history"] = [
        {"role": "user", "content": "I nod to Mira at the gate."},
        {"role": "assistant", "content": "Mira watches the queue and does not move."},
    ]
    ctx["_regen_beat_experiment"] = True
    return ctx


def test_regen_past_threshold_changes_beat_temperature_and_seed():
    early = regen_draw_params(_BASE_TEMP, _BASE_SEED, 0)
    under = regen_draw_params(_BASE_TEMP, _BASE_SEED, REGEN_BEAT_THRESHOLD - 1)
    late = regen_draw_params(_BASE_TEMP, _BASE_SEED, REGEN_BEAT_THRESHOLD)
    capped = regen_draw_params(_BASE_TEMP, _BASE_SEED, 40)

    assert early["beat"] == ""
    assert under["beat"] == ""
    assert select_regen_beat(REGEN_BEAT_THRESHOLD - 1) == ""
    assert late["beat"].strip() == REGEN_BEAT_LINE
    assert select_regen_beat(REGEN_BEAT_THRESHOLD + 1).strip() == REGEN_BEAT_LINE
    assert select_regen_beat(REGEN_BEAT_THRESHOLD, enabled=False) == ""

    wording = regen_draw_params(_BASE_TEMP, _BASE_SEED, 1)
    assert early["temperature"] < wording["temperature"] < under["temperature"] < late["temperature"]
    assert late["temperature"] == NARRATION_REGEN_TEMP_CEILING
    assert late["temperature"] < 1.0
    assert early["temperature"] <= NARRATION_TEMP_CEILING
    assert capped["temperature"] == NARRATION_REGEN_TEMP_CEILING
    assert early["seed"] != late["seed"]
    assert under["seed"] != late["seed"]
    assert early["nonce"] == ""
    assert late["nonce"] != early["nonce"]
    assert late["nonce"].endswith(f"-{REGEN_BEAT_THRESHOLD}")

    base = _same_turn_context()
    early_ctx = _clone_ctx(base)
    late_ctx = _clone_ctx(base)
    off_ctx = _clone_ctx(base)

    early_draw = apply_regen_draw(
        early_ctx,
        base_temperature=_BASE_TEMP,
        base_seed=_BASE_SEED,
        regen_index=0,
    )
    late_draw = apply_regen_draw(
        late_ctx,
        base_temperature=_BASE_TEMP,
        base_seed=_BASE_SEED,
        regen_index=REGEN_BEAT_THRESHOLD,
    )
    assert early_draw["temperature"] == early["temperature"]
    assert late_draw["seed"] == late["seed"]
    assert early_ctx["inference"]["seed"] == early["seed"]
    assert late_ctx["inference"]["narration_temperature"] == late["temperature"]
    assert late_ctx["_regen_nonce"] == late["nonce"]

    wording_ctx = _clone_ctx(base)
    apply_regen_draw(
        wording_ctx,
        base_temperature=_BASE_TEMP,
        base_seed=_BASE_SEED,
        regen_index=1,
    )
    early_prompt = build_prompt(early_ctx, _USER)
    wording_prompt = build_prompt(wording_ctx, _USER)
    late_prompt = build_prompt(late_ctx, _USER)

    chosen = REGEN_BEAT_LINE
    assert chosen not in early_prompt
    assert chosen not in wording_prompt
    # Same instruction. Temperature and seed differ, and they are not prompt text.
    assert wording_prompt == early_prompt
    assert "1c. CAST:" not in wording_prompt
    assert "2. DECISION" not in wording_prompt
    assert chosen in late_prompt
    # A note, a roll or a told secret already says how the beat goes.
    for key, value in (("_player_ooc", "Kesh stays silent."), ("_skill_roll", {"result": "fail"})):
        assert chosen not in build_prompt({**_clone_ctx(late_ctx), key: value}, _USER)
    assert "1c. CAST:" not in late_prompt
    assert "0b. REGENERATION" not in early_prompt
    assert "0b. REGENERATION" not in late_prompt

    early_stable, _early_volatile, _early_dbg = split_narrator_prompt_at_turn_frame(early_prompt)
    late_stable, late_volatile, _late_dbg = split_narrator_prompt_at_turn_frame(late_prompt)
    assert chosen not in early_stable
    assert chosen not in late_stable
    assert chosen in late_volatile
    history_end = late_volatile.find("</history>")
    beat_at = late_volatile.find(chosen)
    assert history_end >= 0
    assert beat_at > history_end
    assert early_stable == late_stable

    off_ctx["_regen_beat_experiment"] = False
    off_ctx["_regen_index"] = REGEN_BEAT_THRESHOLD + 4
    off_ctx["_regen_nonce"] = "99-9"
    off_prompt = build_prompt(off_ctx, _USER)
    assert chosen not in off_prompt
    # Social wording stays one instruction. The nonce is sampling state, not prompt text.
    assert "nonce=99-9" not in off_prompt
    assert off_prompt == early_prompt
