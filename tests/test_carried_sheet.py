"""Pocket persists across leave/rejoin. Pools heal over five turns away."""

from __future__ import annotations

import pytest

from engine.context import create_context, get_active_character
from engine.god_mode import apply_god_ops
from engine.memory.replay import CHECKPOINT_STATE_KEYS
from engine.presence import add_entity_to_active_scene, remove_entity_from_active_scene
from engine.presence.carried import CARRIED_SHEETS_KEY, RECOVERY_TURNS
from engine.roster_merge import merge_character_roster_from_snapshot
from engine.state_manager import StateManager

PLAYER_ID = "mira_ashford"
SPAWN_ID = "jordan_reed"


def _player(sm):
    player = sm.get_character(PLAYER_ID)
    out = dict(player)
    out.setdefault("character_id", PLAYER_ID)
    return out


def _live(ctx, name):
    return get_active_character(ctx, name)


@pytest.fixture
def carried():
    sm = StateManager(world_name="ashfall_crossing")
    ctx = create_context(
        state_manager=sm,
        characters=[_player(sm)],
        user_character=PLAYER_ID,
        scene="Crossing Gate",
        mode="api",
    )
    ctx["turn_count"] = 4
    ok, name = add_entity_to_active_scene(SPAWN_ID, ctx)
    assert ok
    row = _live(ctx, name)
    row["state"]["inventory"] = [{"id": "house_key", "name": "House Key", "qty": 2}]
    row["state"]["stats"]["hp"] = 10
    row["state"]["stats"]["max_hp"] = 100
    row["state"]["cooldowns"] = {"jab": 4}
    row["state"]["status_effects"] = {"bleeding": 3}
    row["state"]["conditions"] = ["winded"]
    row["state"]["unlocked_techniques"] = ["iron_palm"]
    return ctx, name


def _depart(ctx):
    ok, _ = remove_entity_from_active_scene(SPAWN_ID, ctx)
    assert ok


def _return(ctx):
    ok, name = add_entity_to_active_scene(SPAWN_ID, ctx)
    assert ok
    return _live(ctx, name)


def test_checkpoint_keeps_the_sheet():
    assert CARRIED_SHEETS_KEY in CHECKPOINT_STATE_KEYS


def test_same_turn_keeps_pocket_and_wounds(carried):
    ctx, _name = carried
    _depart(ctx)
    row = _return(ctx)
    assert row["state"]["inventory"] == [{"id": "house_key", "name": "House Key", "qty": 2}]
    assert row["state"]["stats"]["hp"] == 10
    assert row["state"]["cooldowns"] == {"jab": 4}
    assert row["state"]["status_effects"] == {"bleeding": 3}
    assert row["state"]["conditions"] == ["winded"]
    assert row["state"]["unlocked_techniques"] == ["iron_palm"]


def test_partial_recovery_keeps_the_pocket(carried):
    ctx, _name = carried
    _depart(ctx)
    ctx["turn_count"] = 4 + 2
    row = _return(ctx)
    assert row["state"]["inventory"][0]["qty"] == 2
    assert row["state"]["stats"]["hp"] == 46
    assert row["state"]["cooldowns"] == {"jab": 2}
    assert row["state"]["status_effects"] == {"bleeding": 1}
    assert row["state"]["conditions"] == ["winded"]
    assert row["state"]["unlocked_techniques"] == ["iron_palm"]


def test_five_turns_recovers_numbers_only(carried):
    ctx, _name = carried
    _depart(ctx)
    ctx["turn_count"] = 4 + RECOVERY_TURNS
    row = _return(ctx)
    assert row["state"]["inventory"] == [{"id": "house_key", "name": "House Key", "qty": 2}]
    assert row["state"]["stats"]["hp"] == 100
    assert row["state"]["cooldowns"] == {}
    assert row["state"]["status_effects"] == {}
    assert row["state"]["conditions"] == []
    assert row["state"]["unlocked_techniques"] == ["iron_palm"]


def test_god_mode_overwrites_absent_numbers_and_keeps_pocket(carried):
    ctx, name = carried
    _depart(ctx)
    result = apply_god_ops(ctx, [{"op": "vitals", "name": name, "hp": 4}])
    assert result["errors"] == []
    ctx["turn_count"] = 4
    row = _return(ctx)
    assert row["state"]["stats"]["hp"] == 4
    assert row["state"]["inventory"][0]["id"] == "house_key"


def test_merge_publishes_sheets_and_records_a_dropped_body(carried):
    ctx, name = carried
    row = _live(ctx, name)
    other = {"name": "Witness", "character_id": "witness", "state": {}}
    live = {
        "turn_count": 3,
        "user_character": "witness",
        "characters": [other, row],
    }
    snap = {"turn_count": 3, "characters": [dict(other)]}
    assert merge_character_roster_from_snapshot(live, snap)
    stored = snap[CARRIED_SHEETS_KEY]
    assert stored
    assert live[CARRIED_SHEETS_KEY] == stored
    pocket = next(iter(stored.values()))["pocket"]
    assert pocket[0]["id"] == "house_key"


def test_a_bar_settles_at_its_start_not_its_ceiling(carried, monkeypatch):
    ctx, name = carried
    bar = {"id": "heat", "stat_key": "heat", "start": 0, "minimum": 0, "maximum": 100, "bands": []}
    monkeypatch.setattr("engine.resource_bars.bars_from_context", lambda _ctx: [bar])
    _live(ctx, name)["state"]["stats"].update(heat=50, max_heat=100, min_heat=0)
    _depart(ctx)
    ctx["turn_count"] = 4 + RECOVERY_TURNS
    stats = _return(ctx)["state"]["stats"]
    assert stats["heat"] == 0
    assert stats["hp"] == 100


def test_a_status_that_travelled_still_gives_back_what_it_took(carried):
    ctx, name = carried
    _live(ctx, name)["state"]["status_adjusted"] = {"bleeding": -5}
    _depart(ctx)
    assert _return(ctx)["state"]["status_adjusted"] == {"bleeding": -5}


def test_the_dead_stay_away_until_spawned(carried):
    from engine.chat import handle_command
    from engine.presence.carried import commit_absent_pocket, edit_absent_pocket, forget_sent_away
    from engine.presence.occupancy import list_eligible_occupants

    ctx, name = carried
    handle_command(f"/dead {name}", ctx, [])
    forget_sent_away(ctx)
    ctx["turn_count"] = 4 + RECOVERY_TURNS
    commit_absent_pocket(ctx, edit_absent_pocket(ctx, name))
    assert SPAWN_ID not in [row[0] for row in list_eligible_occupants(ctx)]
    assert SPAWN_ID not in [row[0] for row in list_eligible_occupants(ctx, hint=name)]
    assert add_entity_to_active_scene(SPAWN_ID, ctx) == (False, None)

    ok, _ = add_entity_to_active_scene(SPAWN_ID, ctx, raise_dead=True)
    assert ok
    assert _live(ctx, name)["state"]["stats"]["hp"] == 100
    assert "Incapacitated" not in _live(ctx, name)["state"]["conditions"]
    _depart(ctx)
    assert add_entity_to_active_scene(SPAWN_ID, ctx)[0], "alive again, so they come and go"
