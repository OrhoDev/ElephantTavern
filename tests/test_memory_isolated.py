"""memory_isolated is a cross-world leak firewall, not a memory off switch."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from engine.context import _build_active_relations_block, _build_deterministic_state_block
from engine.referenced_entities import build_referenced_entities_block


def _isolated_ctx(**extra):
    base = {
        "memory_isolated": True,
        "memory_session_id": "dm-sess-1",
        "characters": [{"name": "Jordan"}],
        "systems": {"memory": True},
        "sandbox_world_id": "dm_abc123abc123",
        "chat_mode": "character_dm",
    }
    base.update(extra)
    return base


def test_isolated_deterministic_state_queries_sandbox_world():
    with patch("engine.context.prompt_blocks.get_entity_ids_by_names", return_value={}) as mock_ids:
        block = _build_deterministic_state_block(_isolated_ctx())
        mock_ids.assert_called()
        assert mock_ids.call_args.kwargs.get("world_id") == "dm_abc123abc123"
    assert "isolated" not in block.lower()


def test_isolated_relations_query_own_session():
    with patch("engine.context.prompt_blocks.get_active_relations", return_value=[]) as mock_rels:
        block = _build_active_relations_block(_isolated_ctx())
        mock_rels.assert_called()
    assert block == ""


def test_isolated_referenced_entities_uses_sandbox_index():
    state = MagicMock()
    idx = MagicMock()
    idx.entries = []
    idx.cached_embedding_count.return_value = 0
    state.referenced_entity_index = idx
    state.retriever = None
    ctx = _isolated_ctx(
        state_manager=state,
        systems={"memory": True, "referenced_entities": True},
    )
    block, meta = build_referenced_entities_block(ctx, "Jordan walks in.")
    assert meta.get("reason") != "memory_isolated"
    assert meta.get("enabled") is True
    assert block == ""


def test_persona_bootstrap_writes_own_session_when_isolated():
    from api.init_runtime import _inject_persona_bootstrap

    ctx = {
        "memory_isolated": True,
        "memory_session_id": "dm-sess",
        "sandbox_world_id": "dm_abc123abc123",
        "chat_mode": "character_dm",
        "turn_count": 0,
    }
    with patch("engine.memory_store.insert_semantic") as mock_sem, patch(
        "engine.memory_store.insert_episodic"
    ) as mock_epi:
        _inject_persona_bootstrap(ctx, {"name": "Alex", "background": "A tester."})
    assert mock_sem.called
    assert mock_epi.called


def test_run_init_injects_persona_bootstrap_once(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "api.routers.session_init._inject_persona_bootstrap",
        lambda ctx, char: calls.append(str((char or {}).get("name") or "")),
    )
    monkeypatch.setattr(
        "api.routers.session_init._autosave_game_session_turn_log",
        lambda: "sess-init",
    )
    monkeypatch.setattr(
        "engine.studio.library_manager.find_persona_by_id",
        lambda pid: {"character": {"name": "Jordan Reed", "background": "resident"}},
    )
    monkeypatch.setattr(
        "engine.studio.world_authoring.ensure_standalone_world",
        lambda: None,
    )
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda ctx: 1)
    monkeypatch.setattr(
        "engine.context.session_persist.seed_session_roster_locations",
        lambda ctx: 0,
    )
    monkeypatch.setattr(
        "engine.memory.replay.seed_event_sourced_session",
        lambda *a, **k: None,
    )
    from api.routers.session_init import InitRequest, run_init_game

    run_init_game(
        InitRequest(
            standalone=True,
            persona_id="jordan_reed",
            characters=[],
            user_character="jordan_reed",
            scene="Mira and Kesh's Apartment",
        )
    )
    assert calls == ["Jordan Reed"]


def test_create_context_sets_memory_isolated():
    from engine.context import create_context

    sm = MagicMock()
    sm.config = {"system_runtime": {}}
    ctx = create_context(sm, memory_isolated=True)
    assert ctx.get("memory_isolated") is True
