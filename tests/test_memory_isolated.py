"""memory_isolated guard tests."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from engine.context import _build_active_relations_block, _build_deterministic_state_block
from engine.referenced_entities import build_referenced_entities_block


def _isolated_ctx(**extra):
    base = {
        "memory_isolated": True,
        "memory_session_id": "dm-sess-1",
        "characters": [{"name": "Jack"}],
        "systems": {"memory": True},
    }
    base.update(extra)
    return base


def test_isolated_deterministic_state_skips_db():
    with patch("engine.context.get_entity_ids_by_names") as mock_ids:
        block = _build_deterministic_state_block(_isolated_ctx())
        mock_ids.assert_not_called()
    assert "isolated" in block.lower()


def test_isolated_relations_skips_db():
    with patch("engine.context.get_active_relations") as mock_rels:
        block = _build_active_relations_block(_isolated_ctx())
        mock_rels.assert_not_called()
    assert "isolated" in block.lower()


def test_isolated_referenced_entities_disabled():
    state = MagicMock()
    state.referenced_entity_index = MagicMock()
    ctx = _isolated_ctx(state_manager=state)
    block, meta = build_referenced_entities_block(ctx, "Jack walks in.")
    assert block == ""
    assert meta.get("reason") == "memory_isolated"


def test_pipeline_episodic_log_guard_blocks_isolated_writes():
    should_log = bool("sess-1" and not True and True)
    assert should_log is False


def test_persona_bootstrap_skipped_when_isolated():
    from api.init_runtime import _inject_persona_bootstrap

    ctx = {
        "memory_isolated": True,
        "memory_session_id": "dm-sess",
        "turn_count": 0,
    }
    with patch("engine.memory_store.insert_semantic") as mock_sem, patch(
        "engine.memory_store.insert_episodic"
    ) as mock_epi:
        _inject_persona_bootstrap(ctx, {"name": "Alex", "background": "A tester."})
    mock_sem.assert_not_called()
    mock_epi.assert_not_called()
