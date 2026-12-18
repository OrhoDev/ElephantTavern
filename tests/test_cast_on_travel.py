"""Cast wing on a macro site change.

People already with the player stay. Occupancy locals and spawns stay behind
unless the line or the extract brings them. A missing location row is not a goodbye.
"""

from __future__ import annotations

from engine.ese.apply import apply_ese_ops
from engine.location import commit_scene_move
from engine.presence.boundary import apply_scene_side_effects
from engine.presence.occupancy import sync_cast_on_player_site_change
from tests.helpers.encounter_ctx import CAFE as _CAFE, cafe_context as _cafe_context


def _street_cast():
    ctx = _cafe_context()
    ctx["characters"].append(
        {"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}}
    )
    ctx["characters"].append(
        {"name": "Toll Clerk", "character_id": "toll_clerk", "state": {}}
    )
    ctx["systems"] = {"encounters": False}
    return ctx


def _player_move(destination="The Gatehouse"):
    return {
        "type": "attribute",
        "entity": "Jordan Reed",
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
    assert names == ["Jordan Reed", "Ren Carver", "Mira Ashford", "Toll Clerk"]
    assert ctx["scene"] == "The Gatehouse"
    assert out.get("cast_left_behind") in (None, [])
    kim = next(c for c in ctx["characters"] if c["name"] == "Ren Carver")
    assert kim["location"]["current"] == "The Gatehouse"


def test_spawn_at_the_old_site_stays_behind():
    ctx = _street_cast()
    _mark(ctx, "Mira Ashford", "spawn")
    _mark(ctx, "Toll Clerk", "spawn")
    out = apply_ese_ops([_player_move()], ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Mira Ashford" not in names
    assert "Toll Clerk" not in names
    left = out.get("cast_left_behind") or []
    assert "Mira Ashford" in left
    assert "Toll Clerk" in left
    assert "Ren Carver" not in left


def test_analyst_location_elsewhere_drops_a_companion():
    ctx = _street_cast()
    ops = [
        _player_move(),
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "location.current",
            "new_value": "Apartment",
            "_entity_id": 2,
            "committed": True,
        },
    ]
    apply_ese_ops(ops, ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" not in names
    assert "Mira Ashford" in names


def test_analyst_companion_location_keeps_a_spawn():
    ctx = _street_cast()
    _mark(ctx, "Ren Carver", "spawn")
    _mark(ctx, "Mira Ashford", "spawn")
    _mark(ctx, "Toll Clerk", "spawn")
    ops = [
        _player_move(),
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "location.current",
            "new_value": "The Gatehouse",
            "_entity_id": 2,
            "committed": True,
        },
    ]
    apply_ese_ops(ops, ctx, persist_changes=False)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Mira Ashford" not in names
    assert "Toll Clerk" not in names


def test_same_site_room_move_does_not_clear_cast():
    ctx = _cafe_context(scene="Kitchen")
    ctx["characters"].append(dict(_CAFE["ren_carver"]))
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
    _mark(ctx, "Mira Ashford", "spawn")
    _mark(ctx, "Toll Clerk", "spawn")
    ctx["_turn_user_input"] = "I head out with Toll Clerk"
    info = commit_scene_move(ctx, "The Gatehouse")
    assert info
    fin = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Toll Clerk" in names
    assert "Mira Ashford" not in names
    assert "Mira Ashford" in (fin.get("cast_left_behind") or [])


def test_leave_place_with_name_counts_as_co_travel():
    ctx = _street_cast()
    _mark(ctx, "Mira Ashford", "spawn")
    _mark(ctx, "Toll Clerk", "spawn")
    ctx["_turn_user_input"] = "I leave the Crossing Gate with Mira Ashford and walk to the Ember Market."
    info = commit_scene_move(ctx, "The Gatehouse")
    apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in names
    assert "Toll Clerk" not in names


def test_bring_and_i_and_name_count_as_co_travel():
    ctx = _street_cast()
    _mark(ctx, "Ren Carver", "spawn")
    _mark(ctx, "Mira Ashford", "spawn")
    _mark(ctx, "Toll Clerk", "spawn")
    ctx["_turn_user_input"] = "I and Mira Ashford head out. Also bring Toll Clerk."
    info = commit_scene_move(ctx, "The Gatehouse")
    fin = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in names
    assert "Toll Clerk" in names
    assert "Ren Carver" not in names
    assert "Ren Carver" in (fin.get("cast_left_behind") or [])


def test_leave_behind_phrase_drops_a_companion():
    ctx = _street_cast()
    ctx["_turn_user_input"] = "I head out and leave Ren behind"
    info = commit_scene_move(ctx, "The Gatehouse")
    fin = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" not in names
    assert "Mira Ashford" in names
    assert "Ren Carver" in (fin.get("cast_left_behind") or [])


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
        if row.get("name") == "Ren Carver":
            row["_presence_origin"] = "spawn"
    dropped = sync_cast_on_player_site_change(
        ctx,
        previous="Second Cup",
        new_label="The Gatehouse",
    )
    assert dropped == ["Ren Carver"]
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
        new_label="The Gatehouse",
    )
    assert ("occupancy", "location.current", "Living Room") in calls


def _lees_named_knives_context():
    """Jordan + Ren enter Lee's Palace while the player line already names Young."""
    ctx = _cafe_context(scene="Sonic & Knuckles")
    ctx["systems"] = {"encounters": False}
    ctx["state_manager"].locations = list(ctx["state_manager"].locations) + [
        {"id": "sonic-knuckles", "name": "Sonic & Knuckles", "parent": ""},
        {"id": "lees-palace", "name": "Lee's Palace", "parent": ""},
    ]
    ctx["state_manager"].characters["young_courier"] = {
        "character_id": "young_courier",
        "name": "Young Courier",
        "location": "Lee's Palace",
        "encounter_chance": 0.0,
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    ctx["_turn_user_input"] = (
        '*I walk into Lee\'s Palace.* "Young Courier — if you\'re at the door, we talk."'
    )
    return ctx


def test_named_roster_attaches_same_beat_on_side_effects_commit():
    """Narrator/slash place commit: named destination person is cast this beat."""
    ctx = _lees_named_knives_context()
    info = commit_scene_move(ctx, "Lee's Palace")
    assert info
    fin = apply_scene_side_effects(ctx, source="narrator", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Young Courier" in names
    named = (fin or {}).get("named_cast") or {}
    assert "Young Courier" in (named.get("spawned") or [])


def test_named_roster_attaches_same_beat_after_analyst_site_move():
    """Analyst location.current must not wipe a same-beat named destination attach.

    Live flake: Young spawned during after_scene_commit inside the ESE batch,
    then deferred cast sync treated her as a left-behind spawn and dropped her
    before the turn payload was built.
    """
    ctx = _lees_named_knives_context()
    apply_ese_ops(
        [
            {
                "type": "attribute",
                "entity": "Jordan Reed",
                "attribute": "location.current",
                "new_value": "Lee's Palace",
                "_entity_id": 1,
                "committed": True,
            },
            {
                "type": "attribute",
                "entity": "Ren Carver",
                "attribute": "location.current",
                "new_value": "Lee's Palace",
                "_entity_id": 2,
                "committed": True,
            },
        ],
        ctx,
        persist_changes=False,
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Lee's Palace"
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Young Courier" in names, (
        "Young must be on cast the same beat she is named on place entry"
    )


def _ember_mira_context(scene="Ember Market"):
    ctx = _cafe_context(scene=scene)
    ctx["systems"] = {"encounters": True}
    ctx["state_manager"].locations = list(ctx["state_manager"].locations) + [
        {"id": "ember-market", "name": "Ember Market", "parent": ""},
        {"id": "cinder-chapel", "name": "Cinder Chapel", "parent": ""},
        {"id": "caldera-rim", "name": "Caldera Rim", "parent": ""},
    ]
    mira = {
        "character_id": "mira_ashford",
        "name": "Mira Ashford",
        "location": "Ember Market",
        "work_location": "Ember Market",
        "encounter_chance": 0.0,
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    ctx["state_manager"].characters["mira_ashford"] = mira
    return ctx, mira


def test_occupancy_local_drops_on_macro_leave_without_being_named():
    ctx, mira = _ember_mira_context()
    ctx["characters"].append(
        {**mira, "_presence_origin": "occupancy", "state": dict(mira["state"])}
    )
    ctx["_turn_user_input"] = '*We leave the stalls and walk to Cinder Chapel.* "No sermons."'
    info = commit_scene_move(ctx, "Cinder Chapel")
    fin = apply_scene_side_effects(ctx, source="narrator", move_info=info)
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Mira Ashford" not in names
    left = (fin or {}).get("departed") or (fin or {}).get("cast_left_behind") or []
    assert "Mira Ashford" in left


def test_occupancy_local_travels_when_player_brings_them():
    ctx, mira = _ember_mira_context()
    ctx["characters"].append(
        {**mira, "_presence_origin": "occupancy", "state": dict(mira["state"])}
    )
    ctx["_turn_user_input"] = "*I walk to Cinder Chapel with Mira Ashford.*"
    info = commit_scene_move(ctx, "Cinder Chapel")
    apply_scene_side_effects(ctx, source="narrator", move_info=info)
    row = next(c for c in ctx["characters"] if c["name"] == "Mira Ashford")
    assert row.get("_presence_origin") == "session"


def test_named_attach_without_inject_keys_still_drops_on_leave():
    from engine.presence.narrator_cast import apply_narrator_present

    ctx, _mira = _ember_mira_context()
    ctx["_turn_user_input"] = '*I walk into Ember Market.* "If Mira is working the salt rings, we talk."'
    apply_narrator_present(ctx, ["Mira Ashford"])
    assert "Mira Ashford" in [c["name"] for c in ctx["characters"]]
    ctx["_site_local_inject_keys"] = []
    ctx["_turn_user_input"] = '*We leave the stalls and walk to Cinder Chapel.*'
    info = commit_scene_move(ctx, "Cinder Chapel")
    apply_scene_side_effects(ctx, source="narrator", move_info=info)
    assert "Mira Ashford" not in [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in [c["name"] for c in ctx["characters"]]


def test_missing_origin_authored_local_drops_like_occupancy():
    ctx, mira = _ember_mira_context()
    row = dict(mira)
    row.pop("_presence_origin", None)
    ctx["characters"].append(row)
    ctx["_turn_user_input"] = "*I walk to Cinder Chapel.*"
    info = commit_scene_move(ctx, "Cinder Chapel")
    apply_scene_side_effects(ctx, source="narrator", move_info=info)
    assert "Mira Ashford" not in [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in [c["name"] for c in ctx["characters"]]


def test_spawn_at_old_site_drops_unless_brought():
    ctx, mira = _ember_mira_context()
    ctx["characters"].append(
        {**mira, "_presence_origin": "spawn", "state": dict(mira["state"])}
    )
    ctx["_turn_user_input"] = "*I walk to Cinder Chapel.*"
    info = commit_scene_move(ctx, "Cinder Chapel")
    apply_scene_side_effects(ctx, source="narrator", move_info=info)
    assert "Mira Ashford" not in [c["name"] for c in ctx["characters"]]


def test_present_does_not_summon_offsite_local_unless_player_named():
    from engine.presence.narrator_cast import apply_narrator_present

    ctx, _mira = _ember_mira_context(scene="Caldera Rim")
    ctx["_turn_user_input"] = '*Ren peels off.* "I stay on the rim."'
    out = apply_narrator_present(ctx, ["Mira Ashford"])
    assert "Mira Ashford" not in [c["name"] for c in ctx["characters"]]
    assert any(d.get("flag") == "off_site_local" for d in (out.get("dropped") or []))

    ctx["_turn_user_input"] = '*I stay on the rim.* "Mira Ashford — if you followed, talk."'
    out2 = apply_narrator_present(ctx, ["Mira Ashford"])
    assert "Mira Ashford" in [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in (out2.get("spawned") or [])


def test_present_brings_a_local_of_the_site_just_left():
    from engine.presence.narrator_cast import apply_narrator_present

    ctx, _mira = _ember_mira_context(scene="Ember Market")
    ctx["state_manager"].characters["guild_officer_kesh"] = {
        "character_id": "guild_officer_kesh",
        "name": "Guild Officer Kesh",
        "work_location": "Crossing Gate",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    }
    ctx["state_manager"].locations = list(ctx["state_manager"].locations) + [
        {"id": "crossing-gate", "name": "Crossing Gate", "parent": ""},
    ]
    ctx["_turn_user_input"] = "We have reached Ember Market."
    out = apply_narrator_present(
        ctx,
        ["Guild Officer Kesh"],
        departed_site="Crossing Gate",
    )
    assert "Guild Officer Kesh" in [c["name"] for c in ctx["characters"]]
    assert "Guild Officer Kesh" in (out.get("spawned") or [])
    row = next(c for c in ctx["characters"] if c["name"] == "Guild Officer Kesh")
    assert row.get("_presence_origin") == "session"

