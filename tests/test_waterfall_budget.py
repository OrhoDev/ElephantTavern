"""Waterfall token budget allocator."""

from __future__ import annotations

from engine.prompt_budget import (
    WaterfallSettings,
    allocate,
    chars_to_tokens,
    measure_tier1,
    measure_tier1_for_waterfall,
    reallocate_unused,
)


def test_chars_to_tokens_matches_the_nce_estimator():
    from engine.nce.compiler import _estimate_tokens

    text = "x" * 2000
    assert chars_to_tokens(2000) == _estimate_tokens(text)


def test_chars_to_tokens_passthrough_and_floor():
    assert chars_to_tokens(None) is None
    assert chars_to_tokens(0) == 1
    assert chars_to_tokens(4000) == 1000


def test_measure_tier1_sums_chars_ignoring_none():
    assert measure_tier1(["abc", None, "de"]) == 5
    assert measure_tier1([]) == 0


def test_measure_tier1_for_waterfall_caps_history():
    long_hist = ["line " * 500] * 20
    uncapped = measure_tier1_for_waterfall(
        ["scene"],
        long_hist,
        max_history_turns=99,
        max_history_chars=2000,
    )
    assert uncapped <= 2000 + len("scene")


def test_allocate_default_split():
    settings = WaterfallSettings(
        total_cap=10000,
        dialogue_reserved=600,
        technique_share=0.15,
        nce_share=0.70,
        memory_share=0.30,
    )
    b = allocate(settings, tier1_chars=2000)
    assert b.tier1_used == 2000
    assert b.tier2_used == 600
    assert b.tier3_remainder == 7400
    assert b.technique_budget == 1110
    assert b.nce_budget == 4403
    assert b.memory_budget == 1887


def test_technique_ceiling_clamps_share():
    settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
    b = allocate(settings, tier1_chars=0, technique_ceiling=200)
    assert b.technique_budget == 200
    assert b.nce_budget + b.memory_budget == 10000 - 200


def test_reallocate_donates_full_memory_budget_to_nce():
    settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
    b = allocate(settings, tier1_chars=0)
    original_nce = b.nce_budget
    original_mem = b.memory_budget
    reallocate_unused(b, memory_used=0, nce_used=0, favor="nce")
    assert b.memory_budget == 0
    assert b.nce_budget == original_nce + original_mem
    assert b.nce_realloc_from_memory == original_mem


def test_reallocate_donates_partial_slack():
    settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
    b = allocate(settings, tier1_chars=0)
    mem_used = 100
    slack = b.memory_budget - mem_used
    original_nce = b.nce_budget
    reallocate_unused(b, memory_used=mem_used, nce_used=0, favor="nce")
    assert b.memory_budget == mem_used
    assert b.nce_budget == original_nce + slack


def test_total_cap_below_tier1_yields_zero_remainder():
    settings = WaterfallSettings(total_cap=500, dialogue_reserved=600)
    b = allocate(settings, tier1_chars=1000)
    assert b.tier1_used == 1000
    assert b.tier2_used == 0
    assert b.tier3_remainder == 0
    assert b.technique_budget == 0
    assert b.nce_budget == 0
    assert b.memory_budget == 0
