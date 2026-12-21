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
    jordan = {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "is_player": True,
        "personality": "Earnest and loud.",
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren",
        "personality": "REN_ONLY_DRY_PSYCH",
        "speech_style": "Dry.",
        "goals": ["keep the stall open"],
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    guild_officer_kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "personality": "KESH_ONLY_BLUNT_PSYCH",
        "speech_style": "Flat.",
        "goals": ["keep the gate ledger"],
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    ctx = create_context(
        state_manager=sm,
        characters=[jordan, ren, guild_officer_kesh],
        user_character="jordan",
        scene="Garage",
        mode="api",
    )
    ctx["characters"] = [jordan, ren, guild_officer_kesh]
    ctx["_dpr_mode"] = "social"
    prompt = build_prompt(ctx, "Hey Ren")
    ren_card = _slice_named_card(prompt, "Ren Carver")
    guild_officer_kesh_card = _slice_named_card(prompt, "Guild Officer Kesh")
    assert "REN_ONLY_DRY_PSYCH" in ren_card
    assert "REN_ONLY_DRY_PSYCH" not in guild_officer_kesh_card
    assert "KESH_ONLY_BLUNT_PSYCH" in guild_officer_kesh_card
    assert "KESH_ONLY_BLUNT_PSYCH" not in ren_card


def test_empty_card_still_emits_named_tag():
    block = _char_to_narrator_block(
        {"name": "Quiet"},
        turn_count=1,
        context={"user_character": "you", "characters": [{"name": "Quiet"}], "state_manager": None},
    )
    assert block.startswith('<character name="Quiet">')
    assert block.endswith("</character>")


def test_narrator_card_and_active_entities_omit_secret_bodies_pasted_into_prose():
    from engine.secrets import redact_secret_bodies

    hidden = "cinder vault code is the north stairwell"
    known = "the guild already posted the west gate bounty"
    short = "nix-code"
    sm = StateManager(world_name="standalone", enable_retriever=False)
    if isinstance(getattr(sm, "config", None), dict):
        sm.config["character_schema"] = [
            {"name": "caravan_role", "type": "text"},
            {"name": "ash_exposure", "type": "number"},
        ]
    jordan = {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "is_player": True,
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 10, "max_energy": 10},
            "relationships": {},
        },
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren",
        "personality": f"Dry wit. {short}. {hidden}. Also {known}.",
        "appearance": f"Scarred hands and {hidden}.",
        "speech_style": f"Clipped after {hidden}.",
        "goals": [f"hide {hidden}"],
        "combat_behavior": f"Falls back when {hidden} is at risk.",
        "fav_food": f"stew seasoned with {hidden}",
        "base_techniques": ["ember-lance"],
        "world_fields": {
            "caravan_role": f"runner who repeats {hidden}",
            "ash_exposure": 7,
        },
        "secrets": [
            {"id": "vault", "body": hidden, "audiences": ["Ren Carver"]},
            {"id": "bounty", "body": known, "audiences": ["Jordan Reed"]},
            {"id": "short", "body": short, "audiences": ["Ren Carver"]},
        ],
        "state": {
            "stats": {"hp": 10, "max_hp": 10, "energy": 5, "max_energy": 10},
            "relationships": {},
        },
    }
    ctx = create_context(
        state_manager=sm,
        characters=[jordan, ren],
        user_character="jordan",
        scene="Garage",
        mode="api",
    )
    ctx["characters"] = [jordan, ren]
    ctx["turn_count"] = 2
    block = _char_to_narrator_block(ren, turn_count=2, context=ctx)
    assert hidden not in block
    assert short in block
    assert "Dry wit" in block
    assert "Ember Lance" in block
    assert 'name="Ren Carver"' in block
    assert "**Ash Exposure:** 7" in block
    if known in redact_secret_bodies(f"Also {known}.", ctx):
        assert known in block
    else:
        assert known not in block
    prompt = build_prompt(ctx, "Hey Ren")
    start = prompt.find("<active_entities>")
    end = prompt.find("</active_entities>")
    assert start != -1 and end > start
    entities = prompt[start:end]
    assert hidden not in entities
    assert "Dry wit" in entities
    assert "Ember Lance" in entities
