"""Slash-command behaviours that the live QA gauntlet caught drifting."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from engine.chat import handle_command
from engine.context import create_context
from engine.state_manager import StateManager


@contextmanager
def _god_writes():
    """Keep canon slash tests off saves/engine.db. Live cards still update."""
    def _eid(name, **_kwargs):
        return {"guild officer kesh": 1, "ren carver": 2}.get(str(name).lower(), 3)

    with patch("engine.god_mode.set_attribute") as set_attribute, \
         patch("engine.god_mode.set_relation") as set_relation, \
         patch("engine.god_mode.get_entity_id_by_name", side_effect=_eid), \
         patch("engine.god_mode.create_entity", return_value=9), \
         patch("engine.god_mode.ensure_memory_event_id", return_value=None):
        yield set_attribute, set_relation


def _char(name="Guild Officer Kesh", char_id="guild_officer_kesh"):
    return {
        "name": name,
        "character_id": char_id,
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 100},
            "conditions": [],
            "cooldowns": {},
        },
    }


@pytest.fixture()
def slash():
    sm = StateManager(world_name="standalone")
    guild_officer_kesh = _char()
    context = create_context(
        state_manager=sm,
        characters=[guild_officer_kesh],
        user_character="guild_officer_kesh",
        scene="Training hall",
        mode="api",
    )
    return SimpleNamespace(sm=sm, guild_officer_kesh=guild_officer_kesh, context=context)


def test_help_lists_commands(slash):
    events = []
    handle_command("/help", slash.context, events)
    assert len(events) == 1
    text = events[0]["text"]
    for cmd in ("/damage", "/inv", "/condition", "/weather", "/chapter", "/pass", "/mood", "/rel", "/place", "/combat"):
        assert cmd in text


def test_condition_dual_writes_status_and_conditions(slash):
    events = []
    handle_command('/condition "Stunned" 2 Kesh', slash.context, events)
    state = slash.guild_officer_kesh["state"]
    assert state["status_effects"]["Stunned"] == 2
    assert "Stunned" in state["conditions"]


def test_condition_does_not_duplicate_existing_condition(slash):
    slash.guild_officer_kesh["state"]["conditions"].append("stunned")
    handle_command('/condition "Stunned" 2 Kesh', slash.context, [])
    assert slash.guild_officer_kesh["state"]["conditions"] == ["stunned"]


def test_location_move_keeps_recorded_places(slash):
    with patch("engine.context.session_persist.seed_session_roster_locations") as mock_seed:
        handle_command("/location Market square", slash.context, [])
    assert slash.context["scene"] == "Market square"
    assert slash.guild_officer_kesh.get("location", {}).get("current") == "Market square"
    mock_seed.assert_called_once_with(slash.context, keep_recorded=True)


def test_location_commit_runs_occupancy_side_effects(slash):
    slash.context["systems"] = {"encounters": True}
    slash.sm.characters["market_vendor"] = {
        "character_id": "market_vendor",
        "name": "Market Vendor",
        "location": "Market square",
        "state": {"stats": {"hp": 20, "max_hp": 20}},
    }
    with patch("engine.presence.boundary.apply_scene_side_effects") as mock_side:
        mock_side.return_value = {"encounter": {"applied": False, "reason": "test"}}
        handle_command("/location Market square", slash.context, [])
    mock_side.assert_called_once()
    call_kw = mock_side.call_args.kwargs
    assert call_kw.get("source") == "slash_location"
    assert call_kw.get("move_info", {}).get("label") == "Market square"


def test_encounter_reports_when_nobody_is_placed_here(slash):
    # Empty authored + empty world pool: force_encounter must not invent cast.
    slash.sm.characters = {}
    events = []
    handle_command("/encounter", slash.context, events)
    assert len(events) == 1
    text = events[0]["text"]
    assert (
        "Nobody is invented" in text or "empty_pool" in text or "Encounter skipped" in text
    ), text
    assert len(slash.context["characters"]) == 1


def test_encounter_forces_the_authored_local_into_the_scene(slash):
    slash.sm.characters["gate_warden"] = {
        "character_id": "gate_warden",
        "name": "Gate Warden",
        "location": "Training hall",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    events = []
    handle_command("/encounter", slash.context, events)
    names = [c["name"] for c in slash.context["characters"]]
    assert "Gate Warden" in names
    assert "Gate Warden" in events[0]["text"]


def test_remove_quoted_name_with_extra_words(slash):
    ren = _char(name="Ren Carver", char_id="ren_carver")
    slash.context["characters"].append(ren)
    events = []
    with patch("engine.ese_apply.apply_ese_ops") as apply_ops:
        handle_command('/remove Ren "Ren Carver"', slash.context, events)
    apply_ops.assert_not_called()
    names = [c["name"] for c in slash.context["characters"]]
    assert names == ["Guild Officer Kesh"]
    assert any("Removed Ren Carver" in e.get("text", "") for e in events)


def test_remove_falls_back_when_ese_does_not_despawn(slash):
    """A despawn that does not commit must not drop the live roster."""
    events = []
    seen = {}

    def miss(changes, context, *args, **kwargs):
        seen["changes"] = changes
        roster = context.get("characters") or []
        if roster:
            roster.pop(0)
        return {"applied_ops": [{"type": "despawn_entity", "committed": False}]}

    with patch("engine.memory.policy.is_event_sourced_context", return_value=True):
        with patch("engine.ese_apply.apply_ese_ops", side_effect=miss):
            handle_command('/remove "Guild Officer Kesh"', slash.context, events)
    assert [c["name"] for c in slash.context["characters"]] == ["Guild Officer Kesh"]
    assert seen["changes"][0]["type"] == "despawn_entity"
    assert seen["changes"][0]["committed"] is True
    assert not any("Removed Guild Officer Kesh" in e.get("text", "") for e in events)
    assert any(
        "Could not remove" in e.get("text", "") and "Guild Officer Kesh" in e.get("text", "")
        for e in events
    )
    assert "_canon_override_applied" not in slash.context


def test_event_sourced_remove_restores_roster_when_apply_raises(slash):
    events = []

    def boom(changes, context, *args, **kwargs):
        context["characters"].pop(0)
        raise RuntimeError("disk full")

    with patch("engine.memory.policy.is_event_sourced_context", return_value=True):
        with patch("engine.ese_apply.apply_ese_ops", side_effect=boom):
            handle_command('/dead "Guild Officer Kesh"', slash.context, events)
    assert [c["name"] for c in slash.context["characters"]] == ["Guild Officer Kesh"]
    kept = slash.context["characters"][0]
    assert kept["state"]["stats"]["hp"] == 100
    assert "Incapacitated" not in kept["state"]["conditions"]
    assert any("disk full" in e.get("text", "") for e in events)
    assert not any("defeated and removed" in e.get("text", "") for e in events)
    assert "_canon_override_applied" not in slash.context


def test_event_sourced_remove_drops_roster_after_despawn_commits(slash):
    events = []

    def commit(changes, context, *args, **kwargs):
        op = dict(changes[0])
        op["committed"] = True
        op["despawned_name"] = "Guild Officer Kesh"
        return {"applied_ops": [op]}

    with patch("engine.memory.policy.is_event_sourced_context", return_value=True):
        with patch("engine.ese_apply.apply_ese_ops", side_effect=commit):
            handle_command('/remove "Guild Officer Kesh"', slash.context, events)
    assert slash.context["characters"] == []
    assert any("Removed Guild Officer Kesh" in e.get("text", "") for e in events)


def test_mood_command_does_not_store_a_stat(slash):
    events = []
    handle_command('/mood "Guild Officer Kesh" Annoyed', slash.context, events)
    assert "mood" not in ((slash.guild_officer_kesh.get("state") or {}).get("status") or {})
    assert any("not stored" in e.get("text", "") for e in events)


def test_mood_rejects_someone_not_in_scene(slash):
    events = []
    with _god_writes() as (set_attribute, _set_relation):
        handle_command('/mood "Nobody" annoyed', slash.context, events)
    set_attribute.assert_not_called()
    assert "_canon_override_applied" not in slash.context
    assert "not stored" in events[0]["text"]


def test_rel_records_stance_on_the_live_card(slash):
    ren = _char(name="Ren Carver", char_id="ren_carver")
    slash.context["characters"].append(ren)
    events = []
    with _god_writes() as (_set_attribute, set_relation):
        handle_command(
            '/rel "Guild Officer Kesh" "Ren Carver" trusts shared the stall',
            slash.context,
            events,
        )
    args, kwargs = set_relation.call_args
    assert args[0] == 1
    assert args[1] == "trusts"
    assert args[2] == 2
    assert kwargs.get("valence") == "neutral"
    assert kwargs.get("memo") == "shared the stall"
    assert kwargs.get("source") == "god"
    assert slash.guild_officer_kesh["state"]["relationships"]["Ren Carver"] == "trusts"
    assert slash.context.get("_canon_override_applied")
    assert "shared the stall" in events[0]["text"]


def test_place_sets_character_location_without_renaming_the_scene(slash):
    ren = _char(name="Ren Carver", char_id="ren_carver")
    slash.context["characters"].append(ren)
    events = []
    with _god_writes() as (set_attribute, _set_relation):
        with patch("engine.presence.boundary.commit_scene_with_side_effects") as scene_writer:
            handle_command('/place "Guild Officer Kesh" back room', slash.context, events)
            scene_writer.assert_not_called()
    assert slash.context["scene"] == "Training hall"
    assert slash.guild_officer_kesh["location"]["current"] == "back room"
    assert ren.get("location") is None
    loc_calls = [
        call for call in set_attribute.call_args_list
        if len(call.args) > 2 and call.args[1] == "location.current"
    ]
    assert len(loc_calls) == 1
    assert loc_calls[0].args[2] == "back room"
    assert slash.context.get("_canon_override_applied")
    assert any("back room" in e.get("text", "") for e in events)


def test_combat_on_off_uses_the_god_flag(slash):
    events = []
    with _god_writes():
        handle_command("/combat on", slash.context, events)
        assert slash.context.get("combat_active")
        assert slash.context.get("_combat_manual")
        handle_command("/combat off", slash.context, events)
    assert not slash.context.get("combat_active")
    assert "_combat_manual" not in slash.context
    assert any(e.get("text") == "Combat off." for e in events)


def test_damage_missing_target_names_them(slash):
    events = []
    handle_command('/damage 15 "Gate Rival"', slash.context, events)
    assert any("Gate Rival" in e.get("text", "") for e in events)
    assert slash.guild_officer_kesh["state"]["stats"]["hp"] == 100


def test_stat_energy_adjusts_stamina_pool(slash):
    events = []
    handle_command('/stat energy +5 "Guild Officer Kesh"', slash.context, events)
    assert slash.guild_officer_kesh["state"]["stats"]["energy"] == 55
    handle_command('/stat ce -10 "Guild Officer Kesh"', slash.context, events)
    assert slash.guild_officer_kesh["state"]["stats"]["energy"] == 45
    assert "ce" not in slash.guild_officer_kesh["state"]["stats"]


def test_heal_clears_incapacitated_beside_wounded(slash):
    """Recovery is an HP write. Incapacitated must not swallow /heal."""
    slash.guild_officer_kesh["state"]["stats"]["hp"] = 0
    slash.guild_officer_kesh["state"]["conditions"] = ["Incapacitated", "Wounded"]
    events = []
    handle_command('/heal 25 "Guild Officer Kesh"', slash.context, events)
    assert slash.guild_officer_kesh["state"]["stats"]["hp"] == 25
    assert slash.guild_officer_kesh["state"]["conditions"] == ["Wounded"]
    assert any("healed 25" in e.get("text", "") for e in events)


def test_damage_to_zero_applies_incapacitated_beside_wounded(slash):
    slash.guild_officer_kesh["state"]["stats"]["hp"] = 12
    slash.guild_officer_kesh["state"]["conditions"] = ["Wounded"]
    events = []
    handle_command('/damage 12 "Guild Officer Kesh"', slash.context, events)
    assert slash.guild_officer_kesh["state"]["stats"]["hp"] == 0
    assert slash.guild_officer_kesh["state"]["conditions"] == ["Wounded", "Incapacitated"]
    assert any("is defeated" in e.get("text", "") for e in events)


def test_damage_ice_does_not_hit_alice(slash):
    alice = _char(name="Alice", char_id="alice")
    ice = _char(name="Ice", char_id="ice_person")
    for row in (alice, ice):
        row["state"]["stats"]["hp"] = 20
        row["state"]["stats"]["max_hp"] = 20
    slash.context["characters"] = [alice, ice]
    handle_command("/damage 5 ice", slash.context, [])
    assert alice["state"]["stats"]["hp"] == 20
    assert ice["state"]["stats"]["hp"] == 15


def test_give_and_take_sync_story_card_holds():
    from engine.memory.attributes import get_active_relations

    bob = _char(name="Bob", char_id="bob")
    ctx = {
        "memory_session_id": "slash-pocket",
        "turn_count": 4,
        "scene": "Hall",
        "mode": "api",
        "user_character": "bob",
        "state_manager": SimpleNamespace(
            world_name="slash-card-world",
            items_catalog={"lantern": {"id": "lantern", "name": "Lantern"}},
            config={"system_math": {"health_stat": "HP"}},
        ),
        "characters": [bob],
    }

    def holders():
        return [
            str(row.get("subject") or "")
            for row in get_active_relations(ctx["memory_session_id"], ctx)
            if str(row.get("predicate") or "") == "holds"
        ]

    handle_command('/give "Nobody" Lantern', ctx, [])
    assert holders() == []
    assert not bob["state"].get("inventory")

    handle_command("/give Bob Lantern", ctx, [])
    assert any(str(row.get("id")) == "lantern" for row in bob["state"]["inventory"])
    assert holders() == ["Bob"]
    qty = sum(
        int(row.get("qty") or 0)
        for row in bob["state"]["inventory"]
        if str(row.get("id")) == "lantern"
    )
    assert qty == 1

    handle_command('/give "Nobody" Lantern', ctx, [])
    assert holders() == ["Bob"]
    assert sum(
        int(row.get("qty") or 0)
        for row in bob["state"]["inventory"]
        if str(row.get("id")) == "lantern"
    ) == 1

    handle_command("/take Bob Missing", ctx, [])
    assert holders() == ["Bob"]

    handle_command("/take Bob Lantern", ctx, [])
    assert bob["state"]["inventory"] == []
    assert holders() == []


def test_damage_still_writes_hp_when_already_incapacitated(slash):
    slash.guild_officer_kesh["state"]["stats"]["hp"] = 4
    slash.guild_officer_kesh["state"]["conditions"] = ["Incapacitated", "Wounded"]
    events = []
    handle_command('/damage 4 "Guild Officer Kesh"', slash.context, events)
    assert slash.guild_officer_kesh["state"]["stats"]["hp"] == 0
    assert slash.guild_officer_kesh["state"]["conditions"] == ["Incapacitated", "Wounded"]
    assert any("took 4 damage" in e.get("text", "") for e in events)


def test_spawn_sets_canon_flag(slash):
    slash.sm.characters["matthew_patel"] = _char(name="Gate Rival", char_id="matthew_patel")
    events = []
    with patch("engine.memory.policy.is_event_sourced_context", return_value=False):
        handle_command('/spawn "Gate Rival"', slash.context, events)
    names = [c["name"] for c in slash.context["characters"]]
    assert "Gate Rival" in names
    assert names.count("Gate Rival") == 1
    assert slash.context.get("_canon_override_applied")
    assert "gate rival" in (slash.context.get("_turn_allowed_spawns") or [])


def test_event_sourced_spawn_adds_the_character_once(slash):
    slash.sm.characters["matthew_patel"] = _char(name="Gate Rival", char_id="matthew_patel")
    slash.context["memory_mode"] = "event_sourced"
    events = []
    handle_command('/spawn "Gate Rival"', slash.context, events)
    names = [c["name"] for c in slash.context["characters"]]
    assert names.count("Gate Rival") == 1
    assert any("Summoned Gate Rival." in e.get("text", "") for e in events)
    assert slash.context.get("_canon_override_applied")
    rival = next(c for c in slash.context["characters"] if c["name"] == "Gate Rival")
    assert rival.get("_presence_origin") == "spawn"
    from engine.memory_store import _connect

    conn = _connect()
    try:
        n = conn.execute(
            "SELECT COUNT(*) AS n FROM events WHERE type = 'spawn_entity'"
        ).fetchone()["n"]
    finally:
        conn.close()
    assert n >= 1


def test_event_sourced_spawn_drops_roster_when_apply_raises(slash):
    slash.sm.characters["matthew_patel"] = _char(name="Gate Rival", char_id="matthew_patel")
    slash.context["memory_mode"] = "event_sourced"
    before = [c["name"] for c in slash.context["characters"]]

    def boom(changes, context, *args, **kwargs):
        context.setdefault("characters", []).append({"name": "Gate Rival", "state": {}})
        raise RuntimeError("disk full")

    events = []
    with patch("engine.ese_apply.apply_ese_ops", side_effect=boom):
        handle_command('/spawn "Gate Rival"', slash.context, events)
    assert [c["name"] for c in slash.context["characters"]] == before
    assert "_canon_override_applied" not in slash.context
    assert any("disk full" in e.get("text", "") for e in events)
    assert not any("Summoned" in e.get("text", "") for e in events)


def test_event_sourced_spawn_does_not_invent_a_row_when_apply_misses(slash):
    slash.sm.characters["matthew_patel"] = _char(name="Gate Rival", char_id="matthew_patel")
    slash.context["memory_mode"] = "event_sourced"
    before = [c["name"] for c in slash.context["characters"]]
    events = []
    with patch("engine.ese_apply.apply_ese_ops", return_value={"applied_ops": []}):
        handle_command('/spawn "Gate Rival"', slash.context, events)
    assert [c["name"] for c in slash.context["characters"]] == before
    assert "_canon_override_applied" not in slash.context
    assert any(e.get("text") == "Could not spawn Gate Rival." for e in events)


def test_slash_command_preflight_no_name_error():
    import asyncio
    from unittest.mock import MagicMock

    from engine.pipeline import TurnPipeline

    state = MagicMock()
    state.config = {"system_math": {}}
    char = {
        "name": "Test",
        "state": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50, "cooldowns": {}},
    }
    ctx = {
        "state_manager": state,
        "characters": [char],
        "user_character": "Test",
        "scene": "test",
        "world_state": "",
        "history": [],
        "turn_count": 0,
        "systems": {},
        "chrono": {},
        "session_prefs": {},
        "use_inventory": True,
    }
    pipeline = TurnPipeline("/inv", ctx)
    result = asyncio.run(pipeline.run())
    assert result is not None
    assert result.get("diagnostics", {}).get("command_mode") is True


def test_give_uses_the_item_the_story_already_made(slash):
    kesh = slash.guild_officer_kesh
    row = {"id": "session-brass-compass", "name": "Brass Compass", "qty": 1}
    kesh["state"]["inventory"] = [dict(row)]
    slash.context["session_items"] = [dict(row)]
    handle_command('/give "Guild Officer Kesh" "Brass Compass"', slash.context, [])
    held = kesh["state"]["inventory"]
    assert [(r["id"], r["qty"]) for r in held] == [("session-brass-compass", 2)]


@pytest.mark.parametrize("line, words", [
    ("/inventory", "no /inventory command"),
    ("/spawn Mira Ashfrod", "No character named Mira Ashfrod"),
    ("/spawn", "Usage"),
    ("/condition Poisoned 3 Kesh", "Usage"),
    ('/condition "Poisoned" 3 Nobody', "No one named Nobody"),
    ("/stat luck +5 Kesh", "Usage"),
    ("/stat energy +5 Nobody", "No one named Nobody"),
    ("/dead", "Usage"),
    ('/gadd "Arrow" 5', "Usage"),
])
def test_a_command_that_did_nothing_says_why(slash, line, words):
    events = []
    handle_command(line, slash.context, events)
    assert words in events[0]["text"]
    assert not slash.context.get("global_inventory")


def test_command_names_ignore_case(slash):
    handle_command("/Damage 5 Kesh", slash.context, [])
    assert slash.guild_officer_kesh["state"]["stats"]["hp"] == 95
