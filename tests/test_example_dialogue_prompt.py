"""Example dialogue reaches narrator and NPC decision prompts."""

from engine.authoring import (
    build_npc_voice_reference_block,
    character_example_dialogue_for_prompt,
    character_voice_cues_for_intent,
    expand_dialogue_placeholders,
)
from engine.context import _char_to_narrator_block, build_decision_prompt


def test_expand_st_placeholders():
    out = expand_dialogue_placeholders(
        '{{char}}: "Yo."\n{{user}}: "Hi."',
        user="Alice",
        character_name="Bob",
    )
    assert "Bob" in out
    assert "Alice" in out
    assert "{{char}}" not in out


def test_profile_fields_expand_char_tokens():
    char = {
        "name": "Jack Doyle",
        "appearance": "{{char}} carries a clipboard.",
        "personality": "{{char}} is terse with {{user}}.",
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "you",
        "user_character_label": "Alex",
        "characters": [{"name": "Alex"}, char],
        "use_inventory": False,
        "rp_style": "balanced",
        "state_manager": type("SM", (), {"world_name": "test"})(),
    }
    block = _char_to_narrator_block(char, turn_count=0, context=ctx)
    assert "Jack Doyle carries" in block
    assert "terse with Alex" in block
    assert "{{char}}" not in block
    assert "{{user}}" not in block


def test_world_fields_in_narrator_when_lore_on():
    char = {
        "name": "Maki Zenin",
        "appearance": "Tall, scarred.",
        "world_fields": {"curse_grade": "Special Grade", "clan": "Zenin"},
        "base_techniques": [],
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": False,
        "systems": {},
        "state_manager": type(
            "SM",
            (),
            {
                "world_name": "jjk",
                "config": {
                    "lore": True,
                    "character_schema": [
                        {"name": "curse_grade", "type": "enum"},
                        {"name": "clan", "type": "text"},
                    ],
                },
            },
        )(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "**Curse Grade:** Special Grade" in block
    assert "**Clan:** Zenin" in block


def test_world_fields_inject_when_lore_flag_is_off():
    """Lore is always available; the config flag must not hide authored identity."""
    char = {
        "name": "Maki",
        "appearance": "Tall.",
        "world_fields": {"curse_grade": "Special Grade"},
        "base_techniques": [],
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": False,
        "state_manager": type(
            "SM",
            (),
            {
                "world_name": "jjk",
                "config": {
                    "lore": False,
                    "character_schema": [{"name": "curse_grade", "type": "enum"}],
                },
            },
        )(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "**Curse Grade:** Special Grade" in block


def test_world_fields_omitted_when_empty():
    char = {
        "name": "Maki",
        "appearance": "Tall.",
        "world_fields": {"curse_grade": ""},
        "base_techniques": [],
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": False,
        "state_manager": type("SM", (), {"world_name": "jjk", "config": {"lore": False, "mechanics": True}})(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "Special Grade" not in block
    assert "Curse Grade" not in block


def test_example_dialogue_in_player_narrator_block():
    """The session player's own card examples stay inline in their profile."""
    char = {
        "name": "player",
        "appearance": "Tall.",
        "mes_example": '{{char}}: "Flat delivery."',
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": True,
        "rp_style": "balanced",
        "state_manager": type("SM", (), {"world_name": "test"})(),
    }
    block = _char_to_narrator_block(char, turn_count=0, context=ctx)
    assert "Example dialogue" in block
    assert "Flat delivery" in block


def test_npc_examples_go_to_voice_reference_not_profile():
    """NPC card examples live in <voice_reference>, not the per-NPC profile block."""
    char = {
        "name": "Test NPC",
        "appearance": "Tall.",
        "mes_example": '{{char}}: "Flat delivery."',
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "player",
        "characters": [{"name": "player"}, char],
        "use_inventory": True,
        "rp_style": "balanced",
        "state_manager": type("SM", (), {"world_name": "test"})(),
    }
    block = _char_to_narrator_block(char, turn_count=0, context=ctx)
    assert "Example dialogue" not in block

    voice = build_npc_voice_reference_block([char], user="player", world="test")
    assert "<voice_reference>" in voice
    assert "Flat delivery" in voice


def test_dialogue_templates_list_coerced():
    char = {
        "name": "Mira Ashford",
        "mes_example": '"Guild rate or market rate."',
        "dialogue_templates": [
            '"We move at dawn or we don\'t move."',
            '"That\'s not ash on your collar."',
        ],
    }
    out = character_example_dialogue_for_prompt(char)
    assert "We move at dawn" in out
    assert "not ash on your collar" in out


def test_npc_decision_gets_voice_cues_not_verbatim_examples():
    """Planning stage gets non-quotable cues; verbatim lines are narrator-only."""
    rival = {
        "name": "Rival",
        "goals": ["Win"],
        "psychology_and_rp": "Proud",
        "combat_behavior": "Aggressive",
        "speech_style": "Clipped, mocking.",
        "mes_example": '{{char}}: "You call that a punch?"',
        "state": {"stats": {"hp": 10, "max_hp": 10}, "relationships": {}},
    }
    ctx = {
        "scene": "Alley",
        "user_character": "player",
        "characters": [
            {"name": "player", "state": {"stats": {"hp": 10, "max_hp": 10}}},
            rival,
        ],
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    prompt = build_decision_prompt(ctx, "I swing at Rival")
    assert "You call that a punch" not in prompt
    assert "Clipped, mocking." in prompt

    cues = character_voice_cues_for_intent(rival, user="player", world="test")
    assert "Clipped, mocking." in cues
    assert "You call that a punch" not in cues
