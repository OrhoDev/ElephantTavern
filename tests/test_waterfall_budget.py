"""
Unit tests for the waterfall token budget allocator.

Run: python -m unittest tests.test_waterfall_budget
"""

from __future__ import annotations

import unittest

from engine.prompt_budget import (
    WaterfallSettings,
    allocate,
    chars_to_tokens,
    measure_tier1,
    measure_tier1_for_waterfall,
    reallocate_unused,
)


class TestBudgetUnits(unittest.TestCase):
    """Waterfall lanes are measured in characters; NCE packs by estimated tokens."""

    def test_chars_to_tokens_matches_the_nce_estimator(self):
        from engine.nce.compiler import _estimate_tokens

        text = "x" * 2000
        self.assertEqual(chars_to_tokens(2000), _estimate_tokens(text))

    def test_chars_to_tokens_passthrough_and_floor(self):
        self.assertIsNone(chars_to_tokens(None))
        self.assertEqual(chars_to_tokens(0), 1)
        self.assertEqual(chars_to_tokens(4000), 1000)


class TestWaterfallBudget(unittest.TestCase):
    def test_measure_tier1_sums_chars_ignoring_none(self):
        self.assertEqual(measure_tier1(["abc", None, "de"]), 5)
        self.assertEqual(measure_tier1([]), 0)

    def test_measure_tier1_for_waterfall_caps_history(self):
        long_hist = ["line " * 500] * 20
        uncapped = measure_tier1_for_waterfall(
            ["scene"],
            long_hist,
            max_history_turns=99,
            max_history_chars=2000,
        )
        self.assertLessEqual(uncapped, 2000 + len("scene"))

    def test_allocate_default_split(self):
        settings = WaterfallSettings(
            total_cap=10000,
            dialogue_reserved=600,
            technique_share=0.15,
            nce_share=0.70,
            memory_share=0.30,
        )
        b = allocate(settings, tier1_chars=2000)
        self.assertEqual(b.tier1_used, 2000)
        self.assertEqual(b.tier2_used, 600)
        # remainder = 7400
        self.assertEqual(b.tier3_remainder, 7400)
        # tech = floor(7400 * 0.15) = 1110
        self.assertEqual(b.technique_budget, 1110)
        # pool = 6290; nce = floor(6290 * 0.7) = 4403; mem = 6290 - 4403 = 1887
        self.assertEqual(b.nce_budget, 4403)
        self.assertEqual(b.memory_budget, 1887)

    def test_technique_ceiling_clamps_share(self):
        settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
        b = allocate(settings, tier1_chars=0, technique_ceiling=200)
        self.assertEqual(b.technique_budget, 200)
        # NCE + mem split absorb the rest of the remainder.
        self.assertEqual(b.nce_budget + b.memory_budget, 10000 - 200)

    def test_reallocate_donates_full_memory_budget_to_nce(self):
        settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
        b = allocate(settings, tier1_chars=0)
        original_nce = b.nce_budget
        original_mem = b.memory_budget
        reallocate_unused(b, memory_used=0, nce_used=0, favor="nce")
        self.assertEqual(b.memory_budget, 0)
        self.assertEqual(b.nce_budget, original_nce + original_mem)
        self.assertEqual(b.nce_realloc_from_memory, original_mem)

    def test_reallocate_donates_partial_slack(self):
        settings = WaterfallSettings(total_cap=10000, dialogue_reserved=0)
        b = allocate(settings, tier1_chars=0)
        mem_used = 100  # well under memory_budget
        slack = b.memory_budget - mem_used
        original_nce = b.nce_budget
        reallocate_unused(b, memory_used=mem_used, nce_used=0, favor="nce")
        self.assertEqual(b.memory_budget, mem_used)
        self.assertEqual(b.nce_budget, original_nce + slack)

    def test_total_cap_below_tier1_yields_zero_remainder(self):
        settings = WaterfallSettings(total_cap=500, dialogue_reserved=600)
        b = allocate(settings, tier1_chars=1000)
        self.assertEqual(b.tier1_used, 1000)
        self.assertEqual(b.tier2_used, 0)
        self.assertEqual(b.tier3_remainder, 0)
        self.assertEqual(b.technique_budget, 0)
        self.assertEqual(b.nce_budget, 0)
        self.assertEqual(b.memory_budget, 0)


if __name__ == "__main__":
    unittest.main()
