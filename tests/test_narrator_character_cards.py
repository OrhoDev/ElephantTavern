"""Narrator cards are named XML so traits stay on the right person."""

from engine.context import _char_to_narrator_block, build_prompt, create_context
from engine.state_manager import StateManager


def _slice_named_card(prompt: str, name: str) -> str:
    open_tag = f'<character name="{name}">'
    start = prompt.find(open_tag)
    assert start != -1, f"missing {open_tag}"
    end = prompt.find("</character>", start)
    assert end != -1
    return prompt[start:end]


def test_two_cast_psychology_stays_inside_the_named_card():
    sm = StateManager(world_name="standalone", enable_retriever=False)
    joh = {
        "name": "Joh",
        "character_id": "joh",
        "is_player": True,
        "personality": "Earnest and loud.",
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    kim = {
        "name": "Ren Carver",
        "character_id": "kim",
        "personality": "KIM_ONLY_DRY_PSYCH",
        "speech_style": "Dry.",
        "goals": ["keep the band booked"],
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    maki = {
        "name": "Guild Officer Kesh",
        "character_id": "maki",
        "personality": "MAKI_ONLY_BLUNT_PSYCH",
        "speech_style": "Flat.",
        "goals": ["get to practice on time"],
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    ctx = create_context(
        state_manager=sm,
        characters=[joh, kim, maki],
        user_character="joh",
        scene="Garage",
        mode="api",
    )
    ctx["characters"] = [joh, kim, maki]
    ctx["_dpr_mode"] = "social"
    prompt = build_prompt(ctx, "Hey Ren")
    kim_card = _slice_named_card(prompt, "Ren Carver")
    maki_card = _slice_named_card(prompt, "Guild Officer Kesh")
    assert "KIM_ONLY_DRY_PSYCH" in kim_card
    assert "KIM_ONLY_DRY_PSYCH" not in maki_card
    assert "MAKI_ONLY_BLUNT_PSYCH" in maki_card
    assert "MAKI_ONLY_BLUNT_PSYCH" not in kim_card


def test_empty_card_still_emits_named_tag():
    block = _char_to_narrator_block(
        {"name": "Quiet"},
        turn_count=1,
        context={"user_character": "you", "characters": [{"name": "Quiet"}], "state_manager": None},
    )
    assert block.startswith('<character name="Quiet">')
    assert block.endswith("</character>")
