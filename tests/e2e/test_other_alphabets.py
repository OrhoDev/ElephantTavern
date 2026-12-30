"""A world, its people and a whole story in another alphabet."""

from __future__ import annotations

import pytest

from engine.name_ids import plain_id
from tests.helpers.mock_model import beat

RU = {
    "world": "Город Пепла", "hero": "Мира Ашфорд", "local": "Кеш", "player": "Иван",
    "here": "Рынок", "there": "Старый мост", "things": ["Яд", "Щит"], "said": "Осторожно, ступенька.",
    "prose": (
        "Утренний туман ложится на прилавки, и торговцы один за другим открывают ставни. Где-то звенит "
        "колокол, пахнет хлебом и мокрым камнем, а у колодца спорят двое возчиков."
    ),
}
JA = {
    "world": "灰の街", "hero": "綾", "local": "彩", "player": "健",
    "here": "市場", "there": "古い橋", "things": ["毒", "盾"], "said": "足元に気をつけて。",
    "prose": (
        "朝の霧が屋台の上に降り、商人たちが一人また一人と鎧戸を開けていく。どこかで鐘が鳴り、"
        "パンと濡れた石の匂いが漂う。井戸のそばでは二人の荷車引きが言い争っている。"
    ),
}


def _speakers(reply: dict) -> dict[str, str]:
    return {row.get("speaker"): row["text"] for row in reply["panels"] if row["type"] != "narration"}


def _build(app, words: dict) -> tuple[str, dict[str, str]]:
    world = plain_id(words["world"], word="world")
    app.post("/authoring/create-world", {
        "world_slug": world, "display_name": words["world"], "setting_blob": words["prose"], "system_directive": "",
    })
    ids = {}
    for who, home in (("hero", ""), ("local", words["here"]), ("player", "")):
        card = {"name": words[who], "type": "persona" if who == "player" else "character", "personality": "x"}
        saved = app.post("/studio/character/save", {
            "world_id": "standalone" if who == "player" else world,
            "char_key": plain_id(words[who], word="character"),
            "character": {**card, "work_location": home} if home else card,
            "is_override": False, "create": True,
        })
        ids[who] = saved["char_key"]
    assert len(set(ids.values())) == 3
    app.post("/studio/world/locations", {
        "world_id": world, "locations": [{"name": words["here"]}, {"name": words["there"]}],
    })
    return world, ids


@pytest.mark.parametrize("words", [RU, JA], ids=["cyrillic", "japanese"])
def test_a_whole_story_in_another_alphabet(app, words):
    world, ids = _build(app, words)
    for shelf in ("items", "techniques", "status", "bars"):
        made = [app.post(f"/library/{shelf}", {"name": name, "description": "x"}) for name in words["things"]]
        assert len({row["id"] for row in made}) == 2 and not any(row["id"].endswith("-2") for row in made)

    app.post("/init", {
        "world": world, "characters": [ids["player"], ids["hero"]], "user_character": ids["player"],
        "persona_id": ids["player"], "scene": words["here"], "play_profile": "adaptive",
    })

    def say(line: str, tags: str = "", speaker: str = "hero") -> dict:
        name = words[speaker]
        app.mock.narrate = lambda _p: beat(f"{tags}{words['prose']}\n<{name}>{words['said']}</{name}>")
        reply = app.turn(line)
        assert "error" not in reply and _speakers(reply) == {name: words["said"]}
        return app.settle()

    def cast(live: dict) -> set[str]:
        return {row["name"] for row in live["characters"]}

    live = say(words["said"])
    assert cast(live) == {words["player"], words["hero"]}
    offer = next(line for line in app.mock.narrator_prompts()[-1].splitlines() if "Not in the scene" in line)
    assert words["local"] in offer and words["hero"] not in offer

    live = say("…", f"<present>{words['hero']}</present>\n<present>{words['local']}</present>\n", "local")
    assert cast(live) == {words["player"], words["hero"], words["local"]}

    live = say("→", f"<scene_update>{words['there']}</scene_update>\n<present>{words['hero']}</present>\n")
    assert live["scene"] == words["there"] and cast(live) == {words["player"], words["hero"]}

    app.restart()
    app.post("/load", {"session_id": live["session_id"]})
    again = app.settle()
    assert again["scene"] == words["there"] and cast(again) == cast(live)


@pytest.mark.parametrize("words", [RU, JA], ids=["cyrillic", "japanese"])
def test_talk_with_a_player_name_and_no_persona(app, words):
    world, ids = _build(app, words)
    app.post("/init", {
        "world": world, "characters": [], "user_character": plain_id(words["player"], word="player", limit=48),
        "user_character_label": words["player"], "chat_mode": "character_dm",
        "target_character_id": ids["hero"], "target_world_id": world, "scene": "Open scene",
        "play_profile": "adaptive",
    })
    app.mock.narrate = lambda _p: beat(f"{words['prose']}\n<{words['hero']}>{words['said']}</{words['hero']}>")
    reply = app.turn(words["said"])
    assert "error" not in reply and _speakers(reply) == {words["hero"]: words["said"]}
