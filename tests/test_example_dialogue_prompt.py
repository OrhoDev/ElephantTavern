"""Example dialogue reaches narrator and NPC decision prompts."""

from engine.authoring import (
    build_npc_voice_reference_block,
    character_example_dialogue_for_prompt,
    character_voice_cues_for_intent,
    expand_dialogue_placeholders,
    npc_qualifies_for_voice_example,
    select_npcs_for_voice_examples,
    spoken_example_bodies,
    voice_sample_without_player_lines,
)
from engine.context import _char_to_narrator_block, build_decision_prompt
from engine.context.prompts.blocks import global_inventory_prompt_block


def _char_with_inventory():
    return {
        "name": "Ren Carver",
        "appearance": "Short red hair.",
        "state": {
            "inventory": [{"id": "cracked-tally-sticks", "qty": 2}],
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
        },
    }


def test_social_narrator_omits_inventory_from_character_block():
    char = _char_with_inventory()
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": True,
        "systems": {"inventory": True},
        "_dpr_mode": "social",
        "state_manager": type("SM", (), {"world_name": "test", "items_catalog": {}})(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "**Inventory:**" not in block
    assert "cracked" not in block.lower()


def test_inventory_stays_off_the_character_card():
    char = _char_with_inventory()
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": True,
        "systems": {"inventory": True},
        "_dpr_mode": "combat",
        "state_manager": type(
            "SM",
            (),
            {
                "world_name": "test",
                "items_catalog": {
                    "cracked-tally-sticks": {
                        "id": "cracked-tally-sticks",
                        "name": "Cracked tally sticks",
                    }
                },
            },
        )(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "**Inventory:**" not in block


def test_now_read_hides_stowed_bags_on_a_social_turn():
    from engine.context.prompts.blocks import build_now_read

    char = _char_with_inventory()
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": True,
        "systems": {"inventory": True},
        "_dpr_mode": "social",
        "rp_style": "romance",
        "scene": "The stall",
        "global_inventory": [{"id": "ember-salt", "qty": 1, "name": "Ember salt"}],
        "session_prefs": {"weather": "Rain"},
        "chrono": {"enabled": True, "day": 2, "minutes": 90, "start_weekday": 0},
        "state_manager": type(
            "SM",
            (),
            {
                "world_name": "test",
                "items_catalog": {
                    "cracked-tally-sticks": {
                        "id": "cracked-tally-sticks",
                        "name": "Cracked tally sticks",
                    }
                },
            },
        )(),
    }
    char["state"]["status_effects"] = {"Soaked": 2}
    text = build_now_read(ctx, place_text="Place: The stall", characters=[char])
    assert "The stall" in text
    assert "Time:" in text
    assert "Late Night" in text
    assert "do not name" not in text.lower()
    assert "Weather: Rain" in text
    assert "cracked" not in text.lower()
    assert "ember salt" not in text.lower()
    assert "Soaked" in text
    ctx["_turn_user_input"] = "She reaches for the cracked tally sticks."
    named = build_now_read(ctx, place_text="Place: The stall", characters=[char])
    assert "cracked" in named.lower()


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
        "name": "Jordan Reed",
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
    assert "Jordan Reed carries" in block
    assert "terse with Alex" in block
    assert "{{char}}" not in block
    assert "{{user}}" not in block


def test_world_fields_in_narrator_when_lore_on():
    char = {
        "name": "Guild Officer Kesh",
        "appearance": "Tall, scarred.",
        "world_fields": {"guild_standing": "exile", "caravan_role": "gate officer"},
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
                "world_name": "ashfall_crossing",
                "config": {
                    "lore": True,
                    "character_schema": [
                        {"name": "guild_standing", "type": "enum"},
                        {"name": "caravan_role", "type": "text"},
                    ],
                },
            },
        )(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "**Guild Standing:** exile" in block
    assert "**Caravan Role:** gate officer" in block
    assert '<character name="Guild Officer Kesh">' in block


def test_world_fields_inject_when_lore_flag_is_off():
    """Lore is always available; the config flag must not hide authored identity."""
    char = {
        "name": "Kesh",
        "appearance": "Tall.",
        "world_fields": {"guild_standing": "exile"},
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
                "world_name": "ashfall_crossing",
                "config": {
                    "lore": False,
                    "character_schema": [{"name": "guild_standing", "type": "enum"}],
                },
            },
        )(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "**Guild Standing:** exile" in block


def test_world_fields_omitted_when_empty():
    char = {
        "name": "Kesh",
        "appearance": "Tall.",
        "world_fields": {"guild_standing": ""},
        "base_techniques": [],
        "state": {"stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10}},
    }
    ctx = {
        "user_character": "player",
        "characters": [char],
        "use_inventory": False,
        "state_manager": type("SM", (), {"world_name": "ashfall_crossing", "config": {"lore": False, "mechanics": True}})(),
    }
    block = _char_to_narrator_block(char, turn_count=1, context=ctx)
    assert "exile" not in block
    assert "Guild Standing" not in block


def test_voice_sample_drops_scripted_interview_reply():
    raw = (
        'Jordan: "Describe your traits?"\n'
        'Mira Ashford: "Traits, you say? I keep the rim contracts honest."\n'
        'Mira Ashford: "The tea is still warm."'
    )
    out = voice_sample_without_player_lines(raw, "Jordan")
    assert "Describe your traits" not in out
    assert "Traits, you say" not in out
    assert "The tea is still warm." in out

    cadence = (
        "[Jordan] Describe your traits?\n"
        "[Mira Ashford] Traits, you say? I keep the rim contracts honest.\n"
        "[Mira Ashford] The tea is still warm."
    )
    cad_out = voice_sample_without_player_lines(cadence, "Jordan")
    assert "Traits, you say" not in cad_out
    assert "The tea is still warm." in cad_out


def test_voice_reference_drops_mira_interview():
    char = {
        "name": "Mira Ashford",
        "example_dialogue": (
            '{{user}}: "Describe your traits?"\n'
            '{{char}}: "Traits, you say? Well, I suppose there are a few."\n'
            '{{char}}: "The tea is still warm."'
        ),
    }
    block = build_npc_voice_reference_block([char], user="Jordan", world="standalone")
    assert "Traits, you say" not in block
    assert "The tea is still warm." in block
    assert "Do not speak these sample lines." in block
    bodies = spoken_example_bodies(char, user="Jordan", world="standalone")
    assert "the tea is still warm." in bodies
    assert not any("traits, you say" in body for body in bodies)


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
    assert '<character name="player">' in block


def test_voice_reference_examples_only_no_speech_style_duplicate():
    char = {
        "name": "Test NPC",
        "speech_style": "Monotone and dry.",
        "mes_example": '{{char}}: "Flat delivery."',
    }
    voice = build_npc_voice_reference_block([char], user="player", world="test")
    assert "Flat delivery" in voice
    assert "**Speech style:**" not in voice


def test_select_voice_examples_pushes_out_heard_idle_npc():
    mira = {"name": "Mira Ashford", "mes_example": '{{char}}: "Gate closed."'}
    ren = {"name": "Ren Carver", "mes_example": '{{char}}: "Toll up."'}
    idle = {"name": "Quiet Guard", "mes_example": '{{char}}: "…"'}
    history = [
        {"role": "narrator", "content": "Mira watches the void."},
        {
            "role": "narrator",
            "content": (
                '{"narration":"Ren leans on the booth. [[D1:Ren Carver]]",'
                '"dialogue":[{"id":"D1","speaker":"Ren Carver","text":"Names for every cough."}]}'
            ),
        },
    ]
    assert npc_qualifies_for_voice_example("Quiet Guard", user_input="I ask Mira.", history=history) is True
    assert npc_qualifies_for_voice_example("Ren Carver", user_input="I ask Mira.", history=history) is False
    assert npc_qualifies_for_voice_example("Mira Ashford", user_input="I ask Mira.", history=history) is True
    picked = select_npcs_for_voice_examples(
        [mira, ren, idle],
        user_input="I ask Mira.",
        history=history,
        max_npcs=2,
    )
    # Addressed first, then recent speakers; idle unheard stays out when capped.
    assert [c["name"] for c in picked] == ["Mira Ashford", "Ren Carver"]


def test_select_voice_examples_includes_unheard_npc():
    npc = {"name": "New Arrival", "mes_example": '{{char}}: "Hello."'}
    assert npc_qualifies_for_voice_example("New Arrival", user_input="Look around.", history=[]) is True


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


def test_example_dialogue_dict_rows_become_cadence_lines():
    char = {
        "name": "Mira Ashford",
        "example_dialogue": [
            {"speaker": "Mira Ashford", "text": "Don't say that name at the gate."},
            {"speaker": "Mira Ashford", "text": "Mask on. Fog thickens north."},
        ],
    }
    out = character_example_dialogue_for_prompt(char, cadence=True)
    assert "Don't say that name at the gate." in out
    assert "[Mira Ashford]" in out
    assert "{'speaker'" not in out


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
        "personality": "Proud",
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


def test_build_prompt_injects_gated_voice_reference_for_addressed_npc():
    """Addressed NPC cadence lands in <voice_reference>; idle-heard NPCs drop out."""
    from engine.context import build_prompt, create_context
    from engine.state_manager import StateManager

    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "speech_style": "Short.",
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100}},
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "speech_style": "Low voice, clipped.",
        "example_dialogue": [
            {"speaker": "Mira Ashford", "text": "Don't say that name at the gate."},
        ],
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 90, "max_energy": 100}},
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren_carver",
        "speech_style": "Fast talk.",
        "example_dialogue": [
            {"speaker": "Ren Carver", "text": "Ash fog hides pickpockets after five meters."},
        ],
        "state": {"stats": {"hp": 80, "max_hp": 80, "energy": 50, "max_energy": 50}},
    }
    sm = StateManager(world_name="standalone", enable_retriever=False)
    ctx = create_context(
        state_manager=sm,
        characters=[player, mira, ren],
        user_character="jordan_reed",
        scene="Crossing Gate",
        mode="api",
    )
    ctx["characters"] = [player, mira, ren]
    ctx["_dpr_mode"] = "social"
    ctx["history"] = [
        {"role": "player", "content": "I nod at the booth."},
        {
            "role": "narrator",
            "content": 'Ren leans on the booth. "They want names for every cough."',
        },
    ]
    prompt = build_prompt(ctx, "I ask Mira about the toll argument.")
    assert "<voice_reference>" in prompt
    assert "Don't say that name at the gate." in prompt
    assert "Ash fog hides pickpockets" not in prompt
    assert "Example dialogue" not in prompt


def test_character_dm_always_includes_voice_reference():
    """Character DM keeps card cadence every turn, even after the NPC is established."""
    from engine.context import build_prompt, create_context
    from engine.state_manager import StateManager

    player = {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    ren_line = "The radiator just kicked the pipe. I'm not getting up."
    ren = {
        "name": "Ren Carver",
        "character_id": "ren_carver",
        "speech_style": "Monotone and dry.",
        "mes_example": f'{{{{char}}}}: "{ren_line}"',
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    sm = StateManager(world_name="standalone", enable_retriever=False)
    ctx = create_context(
        state_manager=sm,
        characters=[player, ren],
        user_character="jordan",
        scene="Apartment",
        mode="api",
    )
    ctx["chat_mode"] = "character_dm"
    ctx["characters"] = [player, ren]
    ctx["_dpr_mode"] = "social"
    ctx["history"] = [
        {"role": "player", "content": "I toss my bag on the chair."},
        {
            "role": "narrator",
            "content": "<Ren Carver>You're tracking mud again.</>",
        },
    ]
    # No name in the player line — Play gating would drop a heard idle NPC.
    prompt = build_prompt(ctx, "I sit down without saying anything.")
    assert "<voice_reference>" in prompt
    assert ren_line in prompt
    assert "Example dialogue" not in prompt


def test_tagged_prose_recent_speaker_stays_in_voice_reference():
    """Active NPCs speaking via live <Name>...</> tags stay in <voice_reference> on the next turn."""
    ren = {
        "name": "Ren Carver",
        "mes_example": '{{char}}: "Pass the tally sticks. No, the taped pair."',
    }
    sera = {
        "name": "Sera Voss",
        "mes_example": '{{char}}: "Yeah, sure. Whatever keeps the line moving."',
    }
    history = [
        {"role": "player", "content": "I sit down by the counter."},
        {
            "role": "narrator",
            "content": (
                "Rain ticks against the awning. "
                "<Ren Carver>You're dripping on the setlist.</>"
            ),
        },
    ]
    picked = select_npcs_for_voice_examples(
        [ren, sera],
        user_input="I shrug and pull out a chair.",
        history=history,
        max_npcs=1,
    )
    assert [c["name"] for c in picked] == ["Ren Carver"]


def test_voice_reference_keeps_multiline_sample_up_to_480_and_sits_after_resolved():
    """Samples up to 480 chars stay intact without mid-word truncation and sit right before the turn brief."""
    from engine.context import build_prompt, create_context
    from engine.state_manager import StateManager

    long_sample = (
        '{{char}}: "First line of dry banter with a very specific Crossing rhythm."\n'
        '{{char}}: "Second line keeps going past the old two-hundred-forty character wall so the full cadence survives."\n'
        '{{char}}: "Third line finishes cleanly right here without getting chopped mid-sentence."'
    )
    assert 240 < len(long_sample) < 480
    player = {
        "name": "Mira Ashford",
        "character_id": "mira",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren",
        "mes_example": long_sample,
        "state": {"stats": {"hp": 100, "max_hp": 100}},
    }
    voice = build_npc_voice_reference_block([ren], user="Mira Ashford", world="mira_ashford")
    assert "Third line finishes cleanly right here without getting chopped mid-sentence." in voice

    sm = StateManager(world_name="standalone", enable_retriever=False)
    ctx = create_context(
        state_manager=sm,
        characters=[player, ren],
        user_character="mira",
        scene="Ember Market",
        mode="api",
    )
    ctx["characters"] = [player, ren]
    prompt = build_prompt(
        ctx,
        "I ask Ren about rehearsal.",
        npc_decisions="- Ren Carver: DO taps sticks | BEAT annoyed | AT Mira Ashford",
    )
    resolved_idx = prompt.find("<resolved_npc_actions>")
    voice_idx = prompt.find("<voice_reference>")
    cast_idx = prompt.find("Active cast:")
    assert 0 <= resolved_idx < voice_idx < cast_idx

