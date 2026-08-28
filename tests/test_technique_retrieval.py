"""
Unit tests for the FTS5/BM25 technique retriever (Lane M).

Run: python -m unittest tests.test_technique_retrieval
"""

from __future__ import annotations

import unittest

from engine.technique_retrieval import TechniqueRetriever


TECHS = {
    "fireball": "Hurls a roaring sphere of flame at a single target.",
    "ice-shard": "Conjures a sliver of ice and pierces armor.",
    "domain-expansion": "Encloses the area in a sure-hit pocket reality.",
    "bandit-style:slash": "A two-step slash from a bandit's repertoire.",
    "bandit-style:parry": "A wide parry that deflects edged weapons.",
}


class TestTechniqueRetrieval(unittest.TestCase):
    def setUp(self):
        self.retriever = TechniqueRetriever(TECHS, config={})

    def test_bm25_finds_named_technique(self):
        hits = self.retriever.retrieve("I cast fireball at the goblin", allowed_techniques=[])
        titles = [h["title"] for h in hits]
        self.assertIn("fireball", titles)
        self.assertEqual(self.retriever.last_debug["mode"], "bm25")
        self.assertEqual(self.retriever.last_debug["path"], "techniques_fts")

    def test_permission_gate_blocks_disallowed(self):
        hits = self.retriever.retrieve(
            "fireball ice-shard slash",
            allowed_techniques=["ice-shard"],
        )
        titles = {h["title"] for h in hits}
        self.assertIn("ice-shard", titles)
        self.assertNotIn("fireball", titles)
        self.assertGreaterEqual(self.retriever.last_debug["permission_rejections"], 1)

    def test_root_prefix_admits_subtechniques(self):
        hits = self.retriever.retrieve(
            "I parry the slash",
            allowed_techniques=["bandit-style"],
        )
        titles = {h["title"] for h in hits}
        # Both subtechniques live under bandit-style, which is allowed by root.
        self.assertTrue(titles & {"bandit-style:slash", "bandit-style:parry"})

    def test_permission_fallback_inject_when_no_match(self):
        hits = self.retriever.retrieve(
            "completely irrelevant tokens xyzzy",
            allowed_techniques=["fireball"],
        )
        # Falls back to listing the allowed techniques so prompt isn't empty.
        self.assertEqual([h["title"] for h in hits], ["fireball"])
        self.assertTrue(self.retriever.last_debug["permission_fallback_inject"])

    def test_max_chars_caps_payload(self):
        hits = self.retriever.retrieve(
            "fireball ice-shard slash parry domain",
            allowed_techniques=[],
            top_k=10,
            max_chars=80,
        )
        total = sum(len(h.get("text", "")) for h in hits)
        self.assertLessEqual(total, 80)

    def test_catalog_indexes_display_name_and_tags(self):
        retriever = TechniqueRetriever(
            {
                "ember-lance": {
                    "id": "ember-lance",
                    "name": "Ember Lance",
                    "description": "Short-range ash-rite strike.",
                    "tags": ["ash-rite"],
                    "cost": "15 Stamina",
                }
            },
            config={},
        )
        hits = retriever.retrieve("I use Ember Lance", allowed_techniques=["ember-lance"])
        self.assertTrue(hits)
        self.assertEqual(hits[0]["title"], "ember-lance")
        self.assertIn("Ember Lance", hits[0]["text"])
        self.assertNotIn("ROOT", hits[0]["text"])

        tag_hits = retriever.retrieve("an ash-rite blast", allowed_techniques=["ember-lance"])
        self.assertTrue(tag_hits)

    def test_retrieve_mentioned_includes_items_and_statuses(self):
        retriever = TechniqueRetriever(
            {"ember-lance": "A heat line."},
            config={},
            items={"ember-salt-vial": {"name": "Ember-salt vial", "description": "Fuel for ash-rites."}},
            statuses={"stunned": {"name": "Stunned", "description": "Cannot use techniques while dazed."}},
        )
        item_hits = retriever.retrieve_mentioned("the ember-salt vial on the counter", top_k=5)
        kinds = {h["source_type"] for h in item_hits}
        self.assertIn("item", kinds)
        status_hits = retriever.retrieve_mentioned("left stunned and dazed", top_k=5)
        self.assertTrue(any(h["source_type"] == "status" for h in status_hits))

    def test_retrieve_does_not_return_items(self):
        retriever = TechniqueRetriever(
            {"ember-lance": "A heat line."},
            config={},
            items={"ember-salt-vial": {"name": "Ember-salt vial", "description": "Fuel for ash-rites."}},
        )
        hits = retriever.retrieve("ember-salt vial fuel", allowed_techniques=["ember-lance"])
        self.assertTrue(all(h.get("source_type") == "technique" for h in hits))

    def test_disabled_short_circuits(self):
        retriever = TechniqueRetriever(TECHS, config={"rag": {"enabled": False}})
        self.assertEqual(retriever.retrieve("fireball", []), [])
        self.assertEqual(retriever.last_debug["reason"], "rag_disabled")


if __name__ == "__main__":
    unittest.main()
