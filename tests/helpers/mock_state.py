"""MagicMock state_manager with a built ReferencedEntityIndex."""

from __future__ import annotations

from unittest.mock import MagicMock

from engine.referenced_entities import ReferencedEntityIndex


def mock_state(characters=None, techniques=None, items=None, world_rules=None, statuses=None):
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


_mock_state = mock_state
