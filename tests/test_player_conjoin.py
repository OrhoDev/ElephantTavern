"""Persona (mind) + world PC (body) conjunction at play init."""

from api.init_runtime import conjoin_player_persona_on_roster
from engine.player_conjoin import conjoin_persona_and_character, should_conjoin_persona_body
from engine.state_manager import StateManager


def test_should_conjoin_when_pc_and_persona_differ():
    body = {
        "character_id": "yuji",
        "name": "Yuji Itadori",
        "type": "character",
        "base_techniques": ["divergent-fist"],
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    mind = {"type": "persona", "name": "Joh Persona", "personality": "Bold"}
    assert should_conjoin_persona_body(
        user_character_id="yuji",
        persona_id="joh_persona",
        body=body,
        mind=mind,
    )


def test_should_not_conjoin_persona_only_token():
    mind = {"type": "persona", "character_id": "joh_persona", "name": "Joh"}
    assert not should_conjoin_persona_body(
        user_character_id="joh_persona",
        persona_id="joh_persona",
        body=mind,
        mind=mind,
    )


def test_conjoin_keeps_body_mechanics_and_mind_voice():
    body = {
        "character_id": "yuji",
        "name": "Yuji Itadori",
        "personality": "World-default upbeat",
        "speech_style": "Casual",
        "base_techniques": ["divergent-fist"],
        "inventory": [{"id": "uniform", "qty": 1}],
        "state": {
            "stats": {"hp": 80, "max_hp": 100},
            "relationships": {"Megumi": "ally"},
        },
    }
    mind = {
        "type": "persona",
        "name": "Joh Persona",
        "personality": "Dry, clinical",
        "speech_style": "Deadpan drawl",
        "mes_example": '{{user}}: "Sit down."',
        "appearance": "Wire glasses, parka",
    }
    merged = conjoin_persona_and_character(body, mind, persona_id="joh_persona")

    assert merged["character_id"] == "yuji"
    assert merged["name"] == "Yuji Itadori"
    assert merged["personality"] == "Dry, clinical"
    assert merged["speech_style"] == "Deadpan drawl"
    assert merged["mes_example"] == '{{user}}: "Sit down."'
    assert merged["appearance"] == "Wire glasses, parka"
    assert merged["base_techniques"] == ["divergent-fist"]
    assert merged["state"]["stats"]["hp"] == 80
    assert merged["state"]["relationships"]["Megumi"] == "ally"
    assert merged["conjoined"] is True
    assert merged["persona_id"] == "joh_persona"
    assert merged["type"] == "character"


def test_conjoin_player_persona_on_roster_updates_active_chars():
    state = StateManager(world_name="ashfall_crossing")
    body = {
        "character_id": "yuji",
        "name": "Yuji Itadori",
        "base_techniques": ["divergent-fist"],
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    state.characters["yuji"] = dict(body)
    active = [dict(body), {"character_id": "megumi", "name": "Megumi"}]
    mind = {"type": "persona", "personality": "Player mind voice", "speech_style": "Flat"}

    ok = conjoin_player_persona_on_roster(
        state,
        active,
        user_character_id="yuji",
        persona_character=mind,
        persona_id="joh_persona",
    )
    assert ok is True
    player = next(c for c in active if c.get("character_id") == "yuji")
    assert player["personality"] == "Player mind voice"
    assert player["base_techniques"] == ["divergent-fist"]
    assert player["conjoined"] is True
    assert state.characters["yuji"]["speech_style"] == "Flat"
