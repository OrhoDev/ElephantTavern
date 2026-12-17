"""FTS5/BM25 technique retriever (Lane M)."""

from __future__ import annotations

import pytest

from engine.technique_retrieval import TechniqueRetriever

TECHS = {
    "fireball": "Hurls a roaring sphere of flame at a single target.",
    "ice-shard": "Conjures a sliver of ice and pierces armor.",
    "domain-expansion": "Encloses the area in a sure-hit pocket reality.",
    "bandit-style:slash": "A two-step slash from a bandit's repertoire.",
    "bandit-style:parry": "A wide parry that deflects edged weapons.",
}


@pytest.fixture
def retriever():
    return TechniqueRetriever(TECHS, config={})


def test_bm25_finds_named_technique(retriever):
    hits = retriever.retrieve("I cast fireball at the goblin", allowed_techniques=[])
    titles = [h["title"] for h in hits]
    assert "fireball" in titles
    assert retriever.last_debug["mode"] == "bm25"
    assert retriever.last_debug["path"] == "techniques_fts"


def test_permission_gate_blocks_disallowed(retriever):
    hits = retriever.retrieve(
        "fireball ice-shard slash",
        allowed_techniques=["ice-shard"],
    )
    titles = {h["title"] for h in hits}
    assert "ice-shard" in titles
    assert "fireball" not in titles
    assert retriever.last_debug["permission_rejections"] >= 1


def test_root_prefix_admits_subtechniques(retriever):
    hits = retriever.retrieve(
        "I parry the slash",
        allowed_techniques=["bandit-style"],
    )
    titles = {h["title"] for h in hits}
    assert titles & {"bandit-style:slash", "bandit-style:parry"}


def test_permission_fallback_inject_when_no_match(retriever):
    hits = retriever.retrieve(
        "completely irrelevant tokens xyzzy",
        allowed_techniques=["fireball"],
    )
    assert [h["title"] for h in hits] == ["fireball"]
    assert retriever.last_debug["permission_fallback_inject"]


def test_max_chars_caps_payload(retriever):
    hits = retriever.retrieve(
        "fireball ice-shard slash parry domain",
        allowed_techniques=[],
        top_k=10,
        max_chars=80,
    )
    total = sum(len(h.get("text", "")) for h in hits)
    assert total <= 80


def test_catalog_indexes_display_name_and_tags():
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
    assert hits
    assert hits[0]["title"] == "ember-lance"
    assert "Ember Lance" in hits[0]["text"]
    assert "ROOT" not in hits[0]["text"]

    tag_hits = retriever.retrieve("an ash-rite blast", allowed_techniques=["ember-lance"])
    assert tag_hits


def test_retrieve_mentioned_includes_items_and_statuses():
    retriever = TechniqueRetriever(
        {"ember-lance": "A heat line."},
        config={},
        items={"ember-salt-vial": {"name": "Ember-salt vial", "description": "Fuel for ash-rites."}},
        statuses={"stunned": {"name": "Stunned", "description": "Cannot use techniques while dazed."}},
    )
    item_hits = retriever.retrieve_mentioned("the ember-salt vial on the counter", top_k=5)
    kinds = {h["source_type"] for h in item_hits}
    assert "item" in kinds
    status_hits = retriever.retrieve_mentioned("left stunned and dazed", top_k=5)
    assert any(h["source_type"] == "status" for h in status_hits)


def test_retrieve_does_not_return_items():
    retriever = TechniqueRetriever(
        {"ember-lance": "A heat line."},
        config={},
        items={"ember-salt-vial": {"name": "Ember-salt vial", "description": "Fuel for ash-rites."}},
    )
    hits = retriever.retrieve("ember-salt vial fuel", allowed_techniques=["ember-lance"])
    assert all(h.get("source_type") == "technique" for h in hits)


def test_disabled_short_circuits():
    retriever = TechniqueRetriever(TECHS, config={"rag": {"enabled": False}})
    assert retriever.retrieve("fireball", []) == []
    assert retriever.last_debug["reason"] == "rag_disabled"
