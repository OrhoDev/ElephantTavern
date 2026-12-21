"""Session roster player / persona tagging."""

from engine.runtime_roster import (
    dedupe_active_chars,
    finalize_character_dm_roster,
    tag_init_scene_locals,
    tag_session_roster,
)


def test_tag_session_roster_marks_player_and_persona():
    roster = [
        {"character_id": "hero_one", "name": "Hero", "type": "persona"},
        {"character_id": "npc_a", "name": "Guide"},
    ]
    out = tag_session_roster(roster, user_character="hero_one", persona_id="hero_one")
    assert out[0]["is_player"] is True
    assert out[0]["type"] == "persona"
    assert "is_player" not in out[1]


def test_finalize_character_dm_roster_splits_player_and_target():
    roster = [
        {"character_id": "jordan_reed", "name": "Jordan Reed", "is_player": True},
        {"character_id": "jordan_persona", "name": "JORDAN PERSONA", "type": "persona"},
    ]
    out = finalize_character_dm_roster(
        roster,
        user_character_id="jordan_persona",
        persona_id="jordan_persona",
        target_char_id="jordan_reed",
    )
    by_id = {r["character_id"]: r for r in out}
    assert by_id["jordan_reed"].get("is_player") is not True
    assert by_id["jordan_persona"]["is_player"] is True


def test_tag_session_roster_persona_id_only():
    roster = [{"character_id": "p1", "name": "Alex"}]
    out = tag_session_roster(roster, user_character="p1", persona_id="p1")
    assert out[0]["is_player"] is True
    assert out[0]["type"] == "persona"


def test_tag_session_roster_persona_instance_with_mechanics():
    roster = [
        {
            "character_id": "p1",
            "name": "Alex",
            "persona_instance": True,
            "base_techniques": ["strike"],
            "state": {"stats": {"hp": 100, "max_hp": 100}},
        },
    ]
    out = tag_session_roster(roster, user_character="p1", persona_id="p1")
    assert out[0]["is_player"] is True
    assert out[0]["type"] == "character"


def test_dedupe_active_chars_prefers_player_row():
    stub = {"character_id": "jordan_reed", "name": "Jordan Reed"}
    player = {
        "character_id": "jordan_reed",
        "name": "Jordan Reed",
        "is_player": True,
        "persona_instance": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    out = dedupe_active_chars([stub, player, {"character_id": "ren_carver", "name": "Ren Carver"}])
    by_id = {r["character_id"]: r for r in out}
    assert len(by_id) == 2
    assert by_id["jordan_reed"]["is_player"] is True
    assert by_id["jordan_reed"]["persona_instance"] is True


def test_tag_init_scene_locals_marks_workplace_npc_as_occupancy():
    class _SM:
        locations = [
            {"id": "crossing-gate", "name": "Crossing Gate", "parent": ""},
            {"id": "ember-market", "name": "Ember Market", "parent": ""},
        ]
        characters = {
            "guild_officer_kesh": {
                "character_id": "guild_officer_kesh",
                "name": "Guild Officer Kesh",
                "work_location": "Crossing Gate",
            },
            "ren_carver": {
                "character_id": "ren_carver",
                "name": "Ren Carver",
            },
        }

    tagged = tag_session_roster(
        [
            {"character_id": "jordan_reed", "name": "Jordan Reed"},
            {"character_id": "guild_officer_kesh", "name": "Guild Officer Kesh"},
            {"character_id": "ren_carver", "name": "Ren Carver"},
        ],
        user_character="jordan_reed",
    )
    out = tag_init_scene_locals(tagged, scene="Crossing Gate", state_manager=_SM())
    by_id = {r["character_id"]: r for r in out}
    assert by_id["jordan_reed"].get("is_player") is True
    assert by_id["guild_officer_kesh"].get("_presence_origin") == "occupancy"
    assert by_id["ren_carver"].get("_presence_origin") == "session"
