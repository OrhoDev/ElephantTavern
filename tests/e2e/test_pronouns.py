"""The narrator is told how to speak about everybody it reads about."""

from __future__ import annotations

from tests.helpers.mock_model import beat


def _card(prompt: str, name: str) -> str:
    return prompt.split(f'<character name="{name}">')[1].split("</character>")[0]


def _set_ren(app, pronouns: str) -> None:
    card = app.get("/studio/character", params={"world_id": "ashfall_crossing", "char_id": "ren_carver"})
    app.post("/studio/character/save", {
        "world_id": "ashfall_crossing", "char_key": "ren_carver",
        "character": {**(card.get("character") or card), "pronouns": pronouns}, "is_override": False,
    })


def test_pronouns_on_stage_off_stage_and_changed_in_the_middle_of_a_story(app):
    _set_ren(app, "")
    app.play_world()
    app.turn("I look for the officer.")
    app.settle()
    prompt = app.mock.narrator_prompts()[-1]
    assert "**Pronouns:** they/them" in _card(prompt, "Jordan Reed")
    assert "**Pronouns:**" not in _card(prompt, "Ren Carver")  # the card does not say
    now = prompt.split("<now>\n")[1].split("</now>")[0]
    assert "Pronouns: Guild Officer Kesh he/him." in now and "Ren Carver" not in now.split("Pronouns:")[1]

    _set_ren(app, "they/them")
    app.mock.narrate = lambda _p: beat(
        "Ren Carver picks up the handcart, hands over the silver compass and walks off down the lane without a word. "
        "The queue shuffles up by one, and the scribes keep stamping chits behind the glass."
    )
    app.turn("I take the silver compass from Ren.")
    app.settle()
    assert "**Pronouns:** they/them" in _card(app.mock.narrator_prompts()[-1], "Ren Carver")
    notes = [r["prompt"] for r in app.mock.requests if "Extract durable world-state" in r["prompt"]]
    assert "Ren Carver they/them" in notes[-1], [r["prompt"][:80] for r in app.mock.requests]


def test_a_library_card_reaches_a_talk_chat_and_the_players_own_persona(app):
    def say(name: str, pronouns: str) -> None:
        card = app.get("/studio/character", params={"world_id": "standalone", "char_id": name})["character"]
        app.post("/studio/character/save", {
            "world_id": "standalone", "char_key": name, "character": {**card, "pronouns": pronouns}, "is_override": False,
        })

    app.post("/init", {
        "world": "ashfall_crossing", "characters": [], "user_character": "jordan_reed", "persona_id": "jordan_reed",
        "chat_mode": "character_dm", "target_character_id": "mira_ashford", "target_world_id": "ashfall_crossing",
        "scene": "Open scene", "play_profile": "adaptive",
    })
    app.turn("Hello.")
    app.settle()
    say("mira_ashford", "ze/hir")
    say("jordan_reed", "she/they")
    app.turn("Hello again.")
    app.settle()
    prompt = app.mock.narrator_prompts()[-1]
    assert "**Pronouns:** ze/hir" in _card(prompt, "Mira Ashford")
    assert "she/they" in prompt and "Jordan Reed they/them" not in prompt
