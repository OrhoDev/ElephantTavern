"""Narrator prompt assembly dedupe: memory/history, voice, state, relations caps."""

from __future__ import annotations

from engine.context.prompt_blocks import (
    _build_active_relations_block,
    _build_deterministic_state_block,
    _build_scene_social_map,
    history_window_turn_numbers,
    strip_injectable_history_overlap,
)
from engine.context.prompt_system import apply_token_budget
from engine.memory_store import create_entity, normalize_memory_event_id, set_relation


def test_strip_injectable_drops_history_window_turns():
    ctx = {
        "turn_count": 5,
        "max_his_size": 4,
        "history": [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"},
            {"role": "assistant", "content": "d"},
        ],
    }
    excluded = history_window_turn_numbers(ctx)
    assert excluded == [4, 5]
    injectable = {
        3: {"content": "older"},
        4: {"content": "in history"},
        5: {"content": "also in history"},
    }
    trimmed = strip_injectable_history_overlap(injectable, ctx)
    assert list(trimmed.keys()) == [3]


def test_pending_turn_shifts_history_window_back_one():
    """After turn N finishes, history still ends at N-1 until the next submit."""
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    hist = []
    for _ in range(6):
        hist.append(ingest_player_turn("beat"))
        hist.append(ingest_narrator_turn("reply"))
    ctx = {
        "turn_count": 8,
        "max_his_size": 12,
        "history": hist,
        "_pending_turn": {
            "user_input": "You're leaving?",
            "narration": "Sera grabs her bag.",
            "turn_number": 8,
        },
    }
    excluded = history_window_turn_numbers(ctx)
    assert excluded == [2, 3, 4, 5, 6, 7]
    injectable = {1: {"content": "old"}, 2: {"content": "dup"}, 8: {"content": "pending"}}
    trimmed = strip_injectable_history_overlap(injectable, ctx)
    assert list(trimmed.keys()) == [1, 8]


def test_offscene_relations_capped_at_twelve_lines():
    sid = normalize_memory_event_id("rel-cap")
    a = create_entity("Off A", "character", world_id="test")
    b = create_entity("Off B", "character", world_id="test")
    for i in range(20):
        set_relation(
            a,
            f"rel_{i}",
            b,
            strength=float(i) / 20.0,
            valence="neutral",
            memo=f"memo {i}",
            session_id=sid,
        )
    ctx = {
        "memory_session_id": sid,
        "characters": [{"name": "Jordan", "character_id": "jordan", "state": {}}],
        "scene": "Elsewhere",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    block = _build_active_relations_block(ctx)
    lines = [ln for ln in block.splitlines() if ln.strip()]
    assert len(lines) <= 13
    assert any("omitted" in ln for ln in lines)


def test_scene_social_map_clamped_when_huge():
    chars = []
    for i in range(40):
        name = f"Npc{i}"
        rels = {f"Npc{(i + 1) % 40}": "ally"}
        chars.append({"name": name, "state": {"relationships": rels}})
    ctx = {
        "characters": chars,
        "user_character": "npc0",
        "scene": "Hall",
        "memory_session_id": "",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    smap = _build_scene_social_map(ctx)
    assert len(smap) <= 1500


def test_slim_deterministic_state_omits_status_and_voice(monkeypatch):
    monkeypatch.setattr(
        "engine.context.prompt_blocks.get_entity_voice",
        lambda _eid: {"verbosity": 3, "formality": 2, "directness": 4},
    )
    monkeypatch.setattr(
        "engine.context.prompt_blocks.resolve_entity_attributes_for_context",
        lambda _eids, _ctx: {
            "e1": {"status.mood": "wary", "knowledge.toll": "paid"},
        },
    )
    monkeypatch.setattr(
        "engine.context.prompt_blocks.get_entity_ids_by_names",
        lambda _names, world_id=None: {"Mira": "e1"},
    )
    ctx = {
        "characters": [{"name": "Mira", "character_id": "mira", "state": {}}],
        "memory_session_id": "s1",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    full = _build_deterministic_state_block(ctx, slim_for_narrator=False)
    slim = _build_deterministic_state_block(ctx, slim_for_narrator=True)
    assert "mood" not in full.lower()
    assert "knowledge" in full.lower()
    assert "Voice [" in full
    assert "mood" not in slim.lower()
    assert "Voice [" not in slim
    assert "knowledge" in slim.lower()


def test_apply_token_budget_defaults_pruned_profiles(monkeypatch):
    from engine.model_config import TokenBudgetConfig

    budget = TokenBudgetConfig(history_turns=10)
    monkeypatch.setattr(
        "engine.context.prompt_system._load_budget",
        lambda: budget,
    )
    ctx = {"history": [], "token_economy": {}}
    apply_token_budget(ctx)
    assert ctx["token_economy"].get("always_pruned_character_profiles") is True
