"""spawn_entity / despawn_entity analyst ops and scene roster helpers."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from engine.analyst import _normalize_change_item, execute_analyst_pipeline
from engine.chat import handle_command
from engine.context import create_context
from engine.ese_apply import apply_ese_ops
from engine.presence import (
    add_entity_to_active_scene,
    is_entity_in_active_scene,
    remove_entity_from_active_scene,
    resolve_world_entity_key,
)
from engine.state_manager import StateManager

PLAYER_ID = "mira_ashford"
SPAWN_ID = "jordan_reed"


def _player_char(sm):
    player = sm.get_character(PLAYER_ID)
    assert player and isinstance(player, dict)
    out = dict(player)
    out.setdefault("character_id", PLAYER_ID)
    return out


def _roster_parts():
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    context = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    return sm, player, context


@pytest.fixture()
def roster():
    sm, player, context = _roster_parts()
    return SimpleNamespace(sm=sm, player=player, context=context)


def test_resolve_world_entity_key_by_id_and_name(roster):
    assert resolve_world_entity_key(SPAWN_ID, roster.context) == SPAWN_ID
    spawn = roster.sm.get_character(SPAWN_ID)
    assert spawn is not None
    assert resolve_world_entity_key(str(spawn.get("name")), roster.context) == SPAWN_ID


def test_spawn_adds_to_active_roster(roster):
    assert not is_entity_in_active_scene(SPAWN_ID, roster.context)
    ok, name = add_entity_to_active_scene(SPAWN_ID, roster.context)
    assert ok
    assert name
    assert is_entity_in_active_scene(SPAWN_ID, roster.context)
    assert len(roster.context["characters"]) == 2


def test_spawn_idempotent(roster):
    add_entity_to_active_scene(SPAWN_ID, roster.context)
    ok, _ = add_entity_to_active_scene(SPAWN_ID, roster.context)
    assert not ok
    assert len(roster.context["characters"]) == 2


def test_despawn_removes_npc(roster):
    add_entity_to_active_scene(SPAWN_ID, roster.context)
    ok, name = remove_entity_from_active_scene(SPAWN_ID, roster.context)
    assert ok
    assert name
    assert len(roster.context["characters"]) == 1
    assert not is_entity_in_active_scene(SPAWN_ID, roster.context)


def test_despawn_blocks_player(roster):
    ok, _ = remove_entity_from_active_scene(PLAYER_ID, roster.context)
    assert not ok
    assert len(roster.context["characters"]) == 1


@pytest.fixture()
def spawn_apply():
    sm, player, context = _roster_parts()
    context["turn_count"] = 2
    context["memory_session_id"] = 99
    return SimpleNamespace(sm=sm, player=player, context=context)


def test_apply_spawn_entity(spawn_apply):
    with patch("engine.memory_store.push_state_to_db") as mock_push:
        changes = [
            {
                "type": "spawn_entity",
                "entity_id": SPAWN_ID,
                "confidence": 0.9,
                "committed": True,
            }
        ]
        out = apply_ese_ops(
            changes,
            spawn_apply.context,
            session_id=99,
            turn_number=2,
            persist_changes=True,
        )
        assert len(spawn_apply.context["characters"]) == 2
        assert len(out["applied_ops"]) == 1
        assert mock_push.called


def test_apply_despawn_entity(spawn_apply):
    add_entity_to_active_scene(SPAWN_ID, spawn_apply.context)
    changes = [
        {
            "type": "despawn_entity",
            "entity_id": SPAWN_ID,
            "confidence": 0.9,
            "committed": True,
        }
    ]
    out = apply_ese_ops(
        changes,
        spawn_apply.context,
        session_id=99,
        turn_number=2,
        persist_changes=True,
    )
    assert len(spawn_apply.context["characters"]) == 1
    assert len(out["applied_ops"]) == 1


def test_normalize_spawn_entity():
    raw = {"type": "spawn_entity", "entity_id": SPAWN_ID, "confidence": 0.88}
    norm = _normalize_change_item(raw)
    assert norm is not None
    assert norm["type"] == "spawn_entity"
    assert norm["entity_id"] == SPAWN_ID


def test_analyst_pipeline_does_not_spawn_from_arrival_verb():
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    ctx["turn_count"] = 4
    ctx["memory_session_id"] = "spawn-test"
    ctx["_turn_allowed_spawns"] = [SPAWN_ID, "jordan reed"]

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return ('{"changes": []}', 0, 0, "ACTIVE")
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        "Narrator: Jordan Reed arrives and pushes through the gate line beside Mira.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert len(ctx["characters"]) == 1
    assert not any(e.get("type") == "spawn_entity" for e in (out.get("extractions") or []))
    assert not is_entity_in_active_scene(SPAWN_ID, ctx)


def test_player_spawn_command_injects_authored_roster():
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    spawn = sm.get_character(SPAWN_ID)
    assert spawn
    handle_command(f'/spawn "{spawn["name"]}"', ctx, [])
    assert is_entity_in_active_scene(SPAWN_ID, ctx)
    allowed = [str(t).lower() for t in (ctx.get("_turn_allowed_spawns") or [])]
    assert SPAWN_ID in allowed or str(spawn["name"]).lower() in allowed


def test_analyst_pipeline_rejects_unscheduled_spawn():
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    ctx["turn_count"] = 4

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "spawn_entity", "entity_id": "'
                + SPAWN_ID
                + '", '
                '"evidence": "Jordan Reed pushes through the gate line.", "confidence": 0.91}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        "Narrator: Jordan Reed pushes through the gate line and joins Mira.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert len(ctx["characters"]) == 1
    blocked = [e for e in out.get("extractions") or [] if e.get("type") == "spawn_entity"]
    assert blocked and blocked[0].get("flag") == "spawn_not_scheduled"


def test_analyst_pipeline_blocks_player_despawn():
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    ctx["turn_count"] = 5

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "despawn_entity", "entity_id": "'
                + PLAYER_ID
                + '", '
                '"confidence": 0.95}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        "Narrator: Mira walks away.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert len(ctx["characters"]) == 1
    blocked = [e for e in out.get("extractions") or [] if e.get("type") == "despawn_entity"]
    assert blocked and blocked[0].get("flag") == "protected_player"


def test_arrival_verb_does_not_inject_spawn():
    from engine.presence.arrival import maybe_inject_scene_arrival

    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    spawn = sm.get_character(SPAWN_ID)
    assert spawn
    msg = f"Narrator: {spawn['name']} arrives and waves."
    rows = maybe_inject_scene_arrival(msg, [], ctx)
    assert not any(r.get("type") == "spawn_entity" for r in rows)


def test_slides_in_and_comes_in_do_not_inject_spawn():
    from engine.presence.arrival import maybe_inject_scene_arrival

    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    spawn = sm.get_character(SPAWN_ID)
    assert spawn
    for msg in (
        f"Narrator: {spawn['name']} slides in sideways through the porch door "
        "like he timed the drama.",
        f"Narrator: the check comes in while {spawn['name']} appears calm.",
    ):
        rows = maybe_inject_scene_arrival(msg, [], ctx)
        assert not any(r.get("type") == "spawn_entity" for r in rows)


def test_location_current_to_scene_injects_spawn_and_joins_cast():
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    ctx["turn_count"] = 6
    ctx["memory_session_id"] = "arrival-loc"
    spawn = sm.get_character(SPAWN_ID)
    assert spawn
    display = str(spawn.get("name") or SPAWN_ID)

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "attribute", "entity": "'
                + display
                + '", "attribute": "location.current", "new_value": "Crossing Gate", '
                '"confidence": 0.9}, {"type": "milestone", "content": "'
                + display
                + ' arrives at the gate.", "confidence": 0.84}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        f"Narrator: {display} arrives and waves beside Mira.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert is_entity_in_active_scene(SPAWN_ID, ctx)
    spawns = [e for e in out.get("extractions") or [] if e.get("type") == "spawn_entity"]
    assert spawns and spawns[0].get("committed") is True
    locs = [
        e
        for e in out.get("extractions") or []
        if e.get("type") == "attribute" and e.get("attribute") == "location.current"
    ]
    assert locs and locs[0].get("committed") is True, locs
    assert locs[0].get("flag") not in {
        "witness_blocked",
        "entity_not_in_scene",
        "location_interior",
    }


def test_milestone_alone_does_not_summon_offcast_npc():
    from engine.presence.arrival import maybe_inject_scene_arrival

    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    spawn = sm.get_character(SPAWN_ID)
    display = str((spawn or {}).get("name") or SPAWN_ID)
    # Name present, no analyst location.current — verbs do not summon.
    rows = maybe_inject_scene_arrival(
        f"Narrator: Someone mentions {display} in passing.",
        [{"type": "milestone", "content": f"{display} is important.", "confidence": 0.9}],
        ctx,
    )
    assert not any(r.get("type") == "spawn_entity" for r in rows)


def test_analyst_does_not_mint_unresolved_entities(monkeypatch):
    sm = StateManager(world_name="ashfall_crossing")
    player = _player_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    ctx["turn_count"] = 4

    minted = []

    def _mint(*_a, **_k):
        minted.append(1)
        return 99

    monkeypatch.setattr("engine.memory_store.create_entity", _mint)
    monkeypatch.setattr("engine.ese_apply.create_entity", _mint)

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "relation", "subject": "Hallucinated Ghost", '
                '"predicate": "hostile_toward", "object": "'
                + player.get("name", "Mira")
                + '", "strength": 0.9, "valence": "negative", "confidence": 0.95}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        "Narrator: A ghost appears and glares.",
        ctx,
        ask_fn,
        persist_changes=True,
    )
    rels = [e for e in out.get("extractions") or [] if e.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is not True
    assert minted == []
