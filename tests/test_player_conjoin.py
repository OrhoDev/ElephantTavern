"""Persona (mind) + world PC (body) conjunction at play init."""

from api.init_runtime import conjoin_player_persona_on_roster
from engine.player_conjoin import conjoin_persona_and_character, should_conjoin_persona_body
from engine.state_manager import StateManager


def test_should_conjoin_when_pc_and_persona_differ():
    body = {
        "character_id": "jordan_reed",
        "name": "Jordan Reed",
        "type": "character",
        "base_techniques": ["caldera-sprint"],
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    mind = {"type": "persona", "name": "Jordan Reed Persona", "personality": "Bold"}
    assert should_conjoin_persona_body(
        user_character_id="jordan_reed",
        persona_id="jordan_persona",
        body=body,
        mind=mind,
    )


def test_should_not_conjoin_persona_only_token():
    mind = {"type": "persona", "character_id": "jordan_persona", "name": "Jordan Reed"}
    assert not should_conjoin_persona_body(
        user_character_id="jordan_persona",
        persona_id="jordan_persona",
        body=mind,
        mind=mind,
    )


def test_conjoin_keeps_body_mechanics_and_mind_voice():
    body = {
        "character_id": "jordan_reed",
        "name": "Jordan Reed",
        "personality": "World-default upbeat",
        "speech_style": "Casual",
        "base_techniques": ["caldera-sprint"],
        "inventory": [{"id": "uniform", "qty": 1}],
        "state": {
            "stats": {"hp": 80, "max_hp": 100},
            "relationships": {"Ren Carver": "ally"},
        },
    }
    mind = {
        "type": "persona",
        "name": "Jordan Reed Persona",
        "personality": "Dry, clinical",
        "speech_style": "Deadpan drawl",
        "mes_example": '{{user}}: "Sit down."',
        "appearance": "Wire glasses, parka",
    }
    merged = conjoin_persona_and_character(body, mind, persona_id="jordan_persona")

    assert merged["character_id"] == "jordan_reed"
    assert merged["name"] == "Jordan Reed"
    assert merged["personality"] == "Dry, clinical"
    assert merged["speech_style"] == "Deadpan drawl"
    assert merged["mes_example"] == '{{user}}: "Sit down."'
    assert merged["appearance"] == "Wire glasses, parka"
    assert merged["base_techniques"] == ["caldera-sprint"]
    assert merged["state"]["stats"]["hp"] == 80
    assert merged["state"]["relationships"]["Ren Carver"] == "ally"
    assert merged["conjoined"] is True
    assert merged["persona_id"] == "jordan_persona"
    assert merged["type"] == "character"


def test_conjoin_player_persona_on_roster_updates_active_chars():
    state = StateManager(world_name="ashfall_crossing")
    body = {
        "character_id": "jordan_reed",
        "name": "Jordan Reed",
        "base_techniques": ["caldera-sprint"],
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    state.characters["jordan_reed"] = dict(body)
    active = [dict(body), {"character_id": "ren_carver", "name": "Ren Carver"}]
    mind = {"type": "persona", "personality": "Player mind voice", "speech_style": "Flat"}

    ok = conjoin_player_persona_on_roster(
        state,
        active,
        user_character_id="jordan_reed",
        persona_character=mind,
        persona_id="jordan_persona",
    )
    assert ok is True
    player = next(c for c in active if c.get("character_id") == "jordan_reed")
    assert player["personality"] == "Player mind voice"
    assert player["base_techniques"] == ["caldera-sprint"]
    assert player["conjoined"] is True
    assert state.characters["jordan_reed"]["speech_style"] == "Flat"
