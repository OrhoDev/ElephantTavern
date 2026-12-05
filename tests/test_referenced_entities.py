"""Lane R - referenced off-scene entity blurbs."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from engine.referenced_entities import (
    ReferencedEntityIndex,
    build_referenced_entities_block,
    clear_referenced_entity_warm,
    _warm_started,
)


def _mock_state(characters=None, techniques=None, items=None, world_rules=None, statuses=None):
    state = MagicMock()
    state.world_name = "test"
    state.characters = characters or {}
    state.techniques = techniques or {}
    state.techniques_catalog = {
        k: ({"id": k, "name": k, "description": v} if isinstance(v, str) else v)
        for k, v in (techniques or {}).items()
    }
    state.items_catalog = items or {}
    state.status_catalog = statuses or {}
    state.world_rules = world_rules or {}
    state.retriever = None
    idx = ReferencedEntityIndex.build(state)
    state.referenced_entity_index = idx
    return state


def test_off_scene_character_mentioned():
    state = _mock_state(
        characters={
            "gojo": {"name": "Mira Ashford", "appearance": "White hair, blindfold."},
            "yuji": {"name": "Jordan Reed", "appearance": "Pink hair."},
        }
    )
    context = {
        "state_manager": state,
        "characters": [{"name": "Jordan Reed", "character_id": "yuji"}],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(context, "We need help from Mira Ashford right now.")
    assert "Mira Ashford" in block
    assert "not in scene" in block
    assert debug["selected_count"] >= 1
    assert debug["hits"][0]["kind"] == "character"


def test_in_scene_character_skipped():
    state = _mock_state(characters={"gojo": {"name": "Mira Ashford", "appearance": "White hair."}})
    context = {
        "state_manager": state,
        "characters": [{"name": "Mira Ashford", "character_id": "gojo"}],
        "systems": {"referenced_entities": True},
        "token_economy": {},
    }
    block, debug = build_referenced_entities_block(context, "Mira Ashford raises an eyebrow.")
    assert "Mira Ashford" not in block or debug["selected_count"] == 0


def test_technique_fts_mention():
    retriever = MagicMock()
    retriever.retrieve_mentioned.return_value = [
        {
            "id": "tech::Hollow Purple",
            "title": "Hollow Purple",
            "score": 0.9,
            "source_type": "technique",
        }
    ]
    state = _mock_state(
        techniques={"Hollow Purple": "Imaginary mass collision technique."},
    )
    state.retriever = retriever
    context = {
        "state_manager": state,
        "characters": [{"name": "Jordan Reed"}],
        "systems": {"referenced_entities": True},
        "token_economy": {},
    }
    block, debug = build_referenced_entities_block(context, "They discussed imaginary mass collision.")
    assert "Hollow Purple" in block
    assert any(h["kind"] == "technique" and h["source"] == "fts" for h in debug["hits"])


def test_char_cap_drops_extras():
    state = _mock_state(
        characters={
            "a": {"name": "Alpha Longname", "appearance": "A" * 80},
            "b": {"name": "Beta Longname", "appearance": "B" * 80},
            "c": {"name": "Gamma Longname", "appearance": "C" * 80},
        }
    )
    context = {
        "state_manager": state,
        "characters": [],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 1, "referenced_entities_max_chars": 120},
    }
    block, debug = build_referenced_entities_block(
        context, "Alpha Longname Beta Longname Gamma Longname"
    )
    assert debug["selected_count"] == 1
    assert debug["dropped"]


@patch("engine.referenced_entities.embed_text")
def test_semantic_fallback_mocked(mock_embed):
    mock_embed.return_value = [1.0, 0.0, 0.0]
    state = _mock_state(
        characters={"gojo": {"name": "Mira Ashford", "appearance": "The strongest sorcerer."}},
    )
    idx = state.referenced_entity_index
    idx._emb_cache["character::gojo"] = [0.95, 0.1, 0.0]
    context = {
        "state_manager": state,
        "characters": [{"name": "Jordan Reed"}],
        "systems": {"referenced_entities": True, "referenced_entities_semantic": True},
        "token_economy": {},
    }
    block, debug = build_referenced_entities_block(context, "xyz obscure alias mention long enough")
    assert debug.get("semantic_used") is True
    assert debug["selected_count"] >= 1
    assert debug["hits"][0]["source"] == "semantic"
    assert mock_embed.call_count == 1


@patch("engine.referenced_entities.embed_text")
def test_semantic_skips_uncached_entries(mock_embed):
    state = _mock_state(
        characters={
            "gojo": {"name": "Mira Ashford", "appearance": "The strongest sorcerer."},
            "yuji": {"name": "Jordan Reed", "appearance": "Pink hair."},
        },
    )
    context = {
        "state_manager": state,
        "characters": [{"name": "Ren Carver"}],
        "systems": {"referenced_entities": True, "referenced_entities_semantic": True},
        "token_economy": {},
    }
    block, debug = build_referenced_entities_block(context, "xyz obscure alias mention long enough")
    assert debug.get("semantic_used") is not True
    assert debug.get("semantic_skipped_reason") == "embeddings_not_warmed"
    mock_embed.assert_not_called()


def test_disabled_when_system_off():
    state = _mock_state(characters={"gojo": {"name": "Mira Ashford", "appearance": "White hair."}})
    context = {
        "state_manager": state,
        "characters": [],
        "systems": {"referenced_entities": False},
        "token_economy": {},
    }
    block, debug = build_referenced_entities_block(context, "Mira Ashford")
    assert block == ""
    assert debug["enabled"] is False


def test_status_mention_indexed():
    state = _mock_state(
        statuses={"stunned": {"id": "stunned", "name": "Stunned", "description": "Cannot use techniques while dazed."}},
    )
    context = {
        "state_manager": state,
        "characters": [],
        "systems": {"referenced_entities": True},
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(context, "She was left Stunned after the blow.")
    assert "Stunned" in block
    assert any(h["kind"] == "status" for h in debug["hits"])


def test_social_mode_drops_unheld_status_blurbs():
    state = _mock_state(
        statuses={
            "burning": {
                "id": "burning",
                "name": "Burning",
                "description": "On fire — heavy HP loss each turn.",
            }
        },
    )
    context = {
        "state_manager": state,
        "characters": [{"name": "Ren Carver", "state": {"conditions": []}}],
        "systems": {"referenced_entities": True},
        "_dpr_mode": "social",
        "token_economy": {"referenced_entities_max_hits": 5, "referenced_entities_max_chars": 900},
    }
    block, debug = build_referenced_entities_block(
        context, "The grey Toronto light is beginning to fade near the fire exit."
    )
    assert "Burning" not in block
    assert not any(h["kind"] == "status" for h in debug["hits"])


def test_clear_referenced_entity_warm_drops_world_key():
    state = MagicMock()
    state.world_name = "test"
    state.world_path = "worlds/test"
    _warm_started.add("worlds/test")
    clear_referenced_entity_warm(state)
    assert "worlds/test" not in _warm_started

