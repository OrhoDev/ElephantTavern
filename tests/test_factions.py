"""Authored factions: storage, who is told what, and secrets shared by a whole group."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from engine.context import build_decision_prompt, build_prompt
from engine.factions import expand_audiences, narrator_faction_block, normalize_factions_list
from engine.secrets import narrator_secret_lines, secrets_for_character
from engine.studio import world_authoring

PLAN = "The Guild will close the north road at dawn."
GUILD = {
    "name": "Ash Guild",
    "description": "Runs the tolls",
    "goals": "Every road under its seal",
    "members": ["Kesh", "orlan"],
    "enemies": ["Cinder Church"],
}
CHURCH = {"name": "Cinder Church", "members": ["Sister Vael"]}


def _card(name, cid):
    return {"name": name, "character_id": cid, "goals": [], "enemies": [], "personality": "", "state": {}}


def _ctx(*present, factions=(GUILD, CHURCH), audiences=("Ash Guild",), player="Dana"):
    cards = {"kesh": _card("Kesh", "kesh"), "orlan": _card("Orlan Voss", "orlan"), "vael": _card("Sister Vael", "vael")}
    sm = SimpleNamespace(
        secrets=[{"id": "road", "body": PLAN, "audiences": list(audiences)}],
        factions=normalize_factions_list(list(factions)),
        characters=cards, world_name="w", config={}, items_catalog={}, techniques={}, world_rules={},
    )
    cast = [_card(player, "dana"), *(cards[key] for key in present)]
    ctx = {
        "state_manager": sm, "characters": cast, "user_character": "dana", "scene": "Gate", "history": [],
        "important": [], "max_his_size": 5, "turn_count": 1, "chat_mode": "play", "memory_isolated": False,
    }
    return ctx, cards


def test_only_groups_of_people_in_the_scene_are_described():
    ctx, _ = _ctx("kesh")
    block = narrator_faction_block(ctx)
    assert "Ash Guild: Runs the tolls. Wants: Every road under its seal. Against Cinder Church." in block
    assert "Here: Kesh. Not here: Orlan Voss." in block
    assert "- Cinder Church" not in block
    assert narrator_faction_block(_ctx()[0]) == ""
    assert narrator_faction_block(_ctx("kesh", factions=())[0]) == ""


def test_an_enemy_who_was_not_named_back_still_knows_it():
    assert "Ash Guild counts them an enemy." in narrator_faction_block(_ctx("vael")[0])


def test_a_secret_for_a_faction_belongs_to_its_members():
    ctx, cards = _ctx("kesh", "vael")
    knows = [key for key, card in cards.items() if secrets_for_character(ctx, card)]
    assert knows == ["kesh", "orlan"]
    # The shared narrator hears that Kesh hides something, never what.
    assert PLAN not in build_prompt(ctx, "I greet them.")
    assert "Kesh" in narrator_secret_lines(ctx)


def test_the_player_can_belong():
    guild = {**GUILD, "members": ["Kesh", "{{user}}"]}
    ctx, _ = _ctx("kesh", factions=(guild,))
    assert "Here: Dana, Kesh." in narrator_faction_block(ctx)
    assert PLAN in narrator_secret_lines(ctx)


def test_a_person_with_the_same_name_keeps_the_secret_to_themself():
    raven = {"name": "Kesh", "members": ["Sister Vael"]}
    ctx, _ = _ctx("kesh", factions=(raven,))
    assert expand_audiences(ctx, ["Kesh"]) == ["Kesh"]


def test_a_member_called_world_does_not_tell_everybody():
    ctx, cards = _ctx("vael", factions=({**GUILD, "members": ["Kesh", "world"]},))
    assert not secrets_for_character(ctx, cards["vael"])


def test_both_prompts_carry_the_faction():
    ctx, _ = _ctx("kesh")
    assert "<factions>" in build_prompt(ctx, "I greet Kesh.")
    assert "**Belongs to:** Ash Guild" in build_decision_prompt(ctx, "I greet Kesh.")


def test_a_faction_that_is_only_mentioned_gets_one_reference_line():
    from engine.referenced_entities import ReferencedEntityIndex, build_referenced_entities_block

    ctx, _ = _ctx("kesh")
    ctx["state_manager"].referenced_entity_index = ReferencedEntityIndex.build(ctx["state_manager"])
    block, _debug = build_referenced_entities_block(ctx, "What does the Cinder Church want with the Ash Guild?")
    assert "[faction] Cinder Church" in block
    assert "[faction] Ash Guild" not in block


def test_messy_rows_are_cleaned():
    rows = normalize_factions_list({"factions": [
        {"name": " Ash  Guild ", "members": "Kesh; Orlan, kesh", "goals": ["a", "b"], "allies": ["Ash Guild"]},
        {"name": "ash guild"}, {"name": ""}, "x", {"name": "Гильдия"},
    ]})
    assert [r["id"] for r in rows] == ["ash_guild", "гильдия"]
    assert rows[0]["members"] == ["Kesh", "Orlan"]
    assert (rows[0]["goals"], rows[0]["allies"]) == ("a; b", [])
    assert normalize_factions_list(rows) == rows


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", tmp_path)
    (tmp_path / "w").mkdir()
    return tmp_path / "w"


def test_saved_and_read_back(world):
    assert world_authoring.load_factions("w") == []
    world_authoring.save_factions("w", [])
    assert not (world / "factions.json").exists()
    saved = world_authoring.save_factions("w", [GUILD])
    assert world_authoring.load_factions("w") == saved
    world_authoring.save_factions("w", [])
    assert json.loads((world / "factions.json").read_text()) == {"factions": []}


def test_a_broken_file_does_not_stop_the_world(world):
    (world / "factions.json").write_text("{", encoding="utf-8")
    assert world_authoring.load_factions("w") == []


def test_the_world_check_names_what_does_not_resolve(world, monkeypatch):
    from engine.studio import world_linter

    monkeypatch.setattr(world_linter.cs, "list_world_character_ids", lambda _w: ["kesh"])
    monkeypatch.setattr(world_linter.cs, "load_character", lambda _w, _c: {"name": "Kesh"})
    world_authoring.save_factions("w", [GUILD, {"name": "Kesh"}])
    assert [i["code"] for i in world_linter._faction_issues("w")] == [
        "unknown_faction_member", "unknown_faction", "faction_name_clash",
    ]


def test_the_world_check_names_places_that_do_not_exist(world):
    from engine.studio import world_linter

    world_authoring.write_json_atomic(world / "locations.json", {"locations": [
        {"name": "Yard", "parent": "Nowhere", "leads_to": ["yard", "Gone: up the hill"]},
    ]})
    assert [i["message"].split("'")[3] for i in world_linter._place_issues("w")] == ["Nowhere", "Gone"]
