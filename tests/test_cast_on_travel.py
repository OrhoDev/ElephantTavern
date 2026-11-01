"""Cast wing on a macro site change.

People already with the player stay. Occupancy locals and spawns stay behind
unless the line or the extract brings them. A missing location row is not a goodbye.
"""

from __future__ import annotations

from engine.ese.apply import apply_ese_ops
from engine.location import commit_scene_move
from engine.presence.boundary import apply_scene_side_effects
from engine.presence.occupancy import sync_cast_on_player_site_change
from tests.test_encounter import _CAFE, _cafe_context


def _street_cast():
    ctx = _cafe_context()
    ctx["characters"].append(
        {"name": "Scott Pilgrim", "character_id": "scott_pilgrim", "state": {}}
    )
    ctx["characters"].append(
        {"name": "Stephen Stills", "character_id": "stephen_stills", "state": {}}
    )
    ctx["systems"] = {"encounters": False}
    return ctx


def _player_move(destination="Elizabeth Street"):
    return {
        "type": "attribute",
        "entity": "Jack Doyle",
        "attribute": "location.current",
        "new_value": destination,
        "_entity_id": 1,
        "committed": True,
    }


def _mark(ctx, name, origin):
    for row in ctx["characters"]:
        if str(row.get("name") or "") == name:
            row["_presence_origin"] = origin
            return row
    raise AssertionError(name)


def test_continuing_cast_stays_when_the_extract_omits_them():
    ctx = _street_cast()
    out = apply_ese_ops([_player_move()], ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert names == ["Jack Doyle", "Kim Pine", "Scott Pilgrim", "Stephen Stills"]
    assert ctx["scene"] == "Elizabeth Street"
    assert out.get("cast_left_behind") in (None, [])
    kim = next(c for c in ctx["characters"] if c["name"] == "Kim Pine")
    assert kim["location"]["current"] == "Elizabeth Street"


def test_spawn_at_the_old_site_stays_behind():
    ctx = _street_cast()
    _mark(ctx, "Scott Pilgrim", "spawn")
    _mark(ctx, "Stephen Stills", "spawn")
    out = apply_ese_ops([_player_move()], ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jack Doyle" in names
    assert "Kim Pine" in names
    assert "Scott Pilgrim" not in names
    assert "Stephen Stills" not in names
    left = out.get("cast_left_behind") or []
    assert "Scott Pilgrim" in left
    assert "Stephen Stills" in left
    assert "Kim Pine" not in left


def test_analyst_location_elsewhere_drops_a_companion():
    ctx = _street_cast()
    ops = [
        _player_move(),
        {
            "type": "attribute",
            "entity": "Kim Pine",
            "attribute": "location.current",
            "new_value": "Apartment",
            "_entity_id": 2,
            "committed": True,
        },
    ]
    apply_ese_ops(ops, ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" not in names
    assert "Scott Pilgrim" in names


def test_analyst_companion_location_keeps_a_spawn():
    ctx = _street_cast()
    _mark(ctx, "Kim Pine", "spawn")
    _mark(ctx, "Scott Pilgrim", "spawn")
    _mark(ctx, "Stephen Stills", "spawn")
    ops = [
        _player_move(),
        {
            "type": "attribute",
            "entity": "Kim Pine",
            "attribute": "location.current",
            "new_value": "Elizabeth Street",
            "_entity_id": 2,
            "committed": True,
        },
    ]
    apply_ese_ops(ops, ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jack Doyle" in names
    assert "Kim Pine" in names
    assert "Scott Pilgrim" not in names
    assert "Stephen Stills" not in names


def test_same_site_room_move_does_not_clear_cast():
    ctx = _cafe_context(scene="Kitchen")
    ctx["characters"].append(dict(_CAFE["kim_pine"]))
    before = [c["name"] for c in ctx["characters"]]
    dropped = sync_cast_on_player_site_change(
        ctx,
        previous="Apartment",
        new_label="Kitchen",
    )
    assert dropped == []
    assert [c["name"] for c in ctx["characters"]] == before


def test_regex_co_travel_keeps_a_spawn():
    ctx = _street_cast()
    _mark(ctx, "Scott Pilgrim", "spawn")
    _mark(ctx, "Stephen Stills", "spawn")
    ctx["_turn_user_input"] = "I head out with Stephen Stills"
    info = commit_scene_move(ctx, "Elizabeth Street")
    assert info
    fin = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jack Doyle" in names
    assert "Kim Pine" in names
    assert "Stephen Stills" in names
    assert "Scott Pilgrim" not in names
    assert "Scott Pilgrim" in (fin.get("cast_left_behind") or [])


def test_bring_and_i_and_name_count_as_co_travel():
    ctx = _street_cast()
    _mark(ctx, "Kim Pine", "spawn")
    _mark(ctx, "Scott Pilgrim", "spawn")
    _mark(ctx, "Stephen Stills", "spawn")
    ctx["_turn_user_input"] = "I and Scott Pilgrim head out. Also bring Stephen Stills."
    info = commit_scene_move(ctx, "Elizabeth Street")
    fin = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Scott Pilgrim" in names
    assert "Stephen Stills" in names
    assert "Kim Pine" not in names
    assert "Kim Pine" in (fin.get("cast_left_behind") or [])


def test_leave_behind_phrase_drops_a_companion():
    ctx = _street_cast()
    ctx["_turn_user_input"] = "I head out and leave Kim behind"
    info = commit_scene_move(ctx, "Elizabeth Street")
    fin = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" not in names
    assert "Scott Pilgrim" in names
    assert "Kim Pine" in (fin.get("cast_left_behind") or [])


def test_dropped_npc_location_restored_to_departed_site(monkeypatch):
    calls = []

    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda ctx: 1)
    monkeypatch.setattr("engine.memory_store.get_entity_id_by_name", lambda *a, **k: 9)
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda ctx: 3)

    def _set(eid, key, value, *args, **kwargs):
        calls.append((eid, key, value, kwargs.get("source")))

    monkeypatch.setattr("engine.memory_store.set_attribute", _set)

    ctx = _cafe_context()
    ctx["systems"] = {"encounters": False}
    for row in ctx["characters"]:
        if row.get("name") == "Kim Pine":
            row["_presence_origin"] = "spawn"
    dropped = sync_cast_on_player_site_change(
        ctx,
        previous="Second Cup",
        new_label="Elizabeth Street",
    )
    assert dropped == ["Kim Pine"]
    assert ("location.current", "Second Cup") in [(key, value) for _, key, value, _ in calls]


def test_authored_room_restored_when_it_belongs_at_departed_site(monkeypatch):
    calls = []
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda ctx: 1)
    monkeypatch.setattr("engine.memory_store.get_entity_id_by_name", lambda *a, **k: 4)
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda ctx: 3)

    def _set(eid, key, value, *args, **kwargs):
        calls.append((kwargs.get("source"), key, value))

    monkeypatch.setattr("engine.memory_store.set_attribute", _set)

    ctx = _cafe_context(scene="Apartment")
    ctx["systems"] = {"encounters": False}
    ctx["state_manager"].characters["roommate"] = {
        "character_id": "roommate",
        "name": "Roommate",
        "location": "Living Room",
    }
    ctx["characters"].append(
        {
            "name": "Roommate",
            "character_id": "roommate",
            "state": {},
            "_presence_origin": "occupancy",
        }
    )
    sync_cast_on_player_site_change(
        ctx,
        previous="Apartment",
        new_label="Elizabeth Street",
    )
    assert ("occupancy", "location.current", "Living Room") in calls
