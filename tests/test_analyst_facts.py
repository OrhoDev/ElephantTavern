"""What the background analyst may write down, and about whom."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from engine.analyst.extract import maybe_inject_player_quoted_secret, spoken_secret_body
from engine.analyst.pipeline import _beat_text, _raises_count
from engine.analyst.validate import _firewall_blocks
from engine.analyst.validate_ops import outsider_bond_notes
from engine.presence.roster import resolve_world_entity_key
from engine.witness_utils import event_is_scene_public

CAST = ["Jordan Reed", "Ren Carver"]


@pytest.mark.parametrize(
    "line, notes",
    [
        ("I trust Halden with my life.", [("trust", "Halden")]),
        ("I still owe Halden twelve silver.", [("owe", "Halden")]),
        ("My debt to Halden is paid.", [("owe", "Halden")]),
        ("I don't trust Vessa at all.", []),
        ("I never trusted Vessa.", []),
        ("I no longer trust Vessa.", []),
        ("I trust that you slept well.", []),
        ("Ren says Brannoc owes Vessa money.", []),
        ("I know he owes Vessa.", []),
        ("I trust Ren Carver.", []),
    ],
)
def test_only_the_players_own_bonds_are_noted(line, notes):
    assert outsider_bond_notes(line, CAST) == notes


def _spoken(line):
    ctx = {
        "_turn_user_input": line,
        "characters": [{"name": n} for n in CAST],
        "user_character": "Jordan Reed",
        "user_character_label": "Jordan Reed",
    }
    return maybe_inject_player_quoted_secret([], ctx, CAST)


@pytest.mark.parametrize(
    "line", ['"Good morning, did you sleep well?" I ask Ren Carver.', '"That stew smells wonderful tonight," I tell Ren Carver.']
)
def test_small_talk_in_quotes_is_not_a_secret(line):
    assert _spoken(line) == []
    # Nor does it replace what the model reported.
    assert spoken_secret_body({"_turn_user_input": line, "_turn_narration": "Ren nods."}) == ""


@pytest.mark.parametrize(
    "line",
    [
        "I tell Ren Carver tonight's phrase, 'cinder-nine-ash'.",
        '"The key is under the third step." I tell Ren Carver to keep it quiet.',
    ],
)
def test_a_secret_the_player_shares_is_known_to_both(line):
    (row,) = _spoken(line)
    assert set(row["audiences"]) == {"Ren Carver", "Jordan Reed"}


@pytest.mark.parametrize(
    "line, secret",
    [
        ("\"The watchword for the postern gate is 'cinder-nine-ash'. Tell no one,\" I whisper to Ren Carver.",
         "The watchword for the postern gate is 'cinder-nine-ash'."),
        ('I lean toward Ren Carver. "The password is Bluebird. Keep it secret."', "The password is Bluebird."),
        ('"Between us, Ren Carver: I buried the old ledger under the third fence post at the abandoned Dorrin farm."',
         "Between us, Ren Carver: I buried the old ledger under the third fence post at the abandoned Dorrin farm."),
    ],
)
def test_a_secret_told_in_ordinary_words_is_stored(line, secret):
    (row,) = _spoken(line)
    assert row["body"] == secret
    # The model's own report of it is kept as well, not thrown out as dialogue.
    from engine.analyst.extract import parse_analyst_extraction

    report = {"type": "secret_invent", "about": "world", "body": secret, "audiences": ["Ren Carver"]}
    found = parse_analyst_extraction(json.dumps({"changes": [report]}), CAST, context={"_turn_user_input": line})
    assert [r["body"] for r in found] == [secret]


def test_the_word_after_a_material_is_not_always_an_object():
    from engine.story_objects import _material_prop_labels

    assert _material_prop_labels("I wrap my hand in a strip of cloth and watch the stone was cold.") == []
    assert _material_prop_labels("I draw a silver knife and wait.") == [("silver knife", "silver")]


def test_being_paid_more_than_you_carry_is_not_overspending():
    state = {"Jordan Reed": {"inventory.silver": 8}}
    row = {"committed": True, "entity": "Jordan Reed", "attribute": "inventory.silver"}
    assert _raises_count({**row, "new_value": 58}, "Jordan Reed", "inventory.silver", state)
    assert not _raises_count({**row, "new_value": 0}, "Jordan Reed", "inventory.silver", state)
    ctx = {"_turn_user_input": "I give Ren 2 silver.", "_turn_narration": "Ren takes 2 silver."}
    assert "50 silver" not in _beat_text(ctx, "Earlier: Ren paid 50 silver. I give Ren 2 silver.")


@pytest.mark.parametrize("name", ["Кира", "さくら", "Zoë"])
def test_talk_mode_records_partners_with_any_alphabet(name):
    allowed = {name.lower(), "jordan reed"}
    assert not _firewall_blocks(name, allowed)
    assert _firewall_blocks("Борис", allowed)


def test_a_name_inside_another_name_is_someone_else():
    people = {"ann": {"name": "Ann"}, "joanna": {"name": "Joanna"}, "officer": {"name": "Guild Officer Kesh"}}
    ctx = {"state_manager": SimpleNamespace(characters=people, get_character=people.get)}
    assert resolve_world_entity_key("Joanna", ctx) == "joanna"
    assert resolve_world_entity_key("Kesh", ctx) == "officer"
    assert not event_is_scene_public(["Joanna", "Jordan"], ["Ann", "Jordan"])


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()


def test_goals_in_any_alphabet_close_one_at_a_time(db):
    from engine.agenda_manager import (
        complete_session_agenda, get_session_agendas, seed_entity_agendas, slugify_agenda_key,
    )
    from engine.memory_store import create_entity

    eid = create_entity("Кир", "character", world_id="w")
    find, pay = "Найти брата", "Вернуть долг"
    seed_entity_agendas(eid, [{"goal": find, "agenda_key": "find_him"}, {"goal": pay}])
    assert complete_session_agenda(7, eid, slugify_agenda_key(pay), 3, world_id="w") == pay

    def status():
        return {r["goal"]: r["status"] for r in get_session_agendas(7, "w", include_done=True, prompt_visible_only=False)}

    assert status() == {find: "active", pay: "done"}
    # Rewording a goal under its key is the same goal, not a second one.
    seed_entity_agendas(eid, [{"goal": "Найти брата до зимы", "agenda_key": "find_him"}, {"goal": pay}])
    assert status() == {"Найти брата до зимы": "active", pay: "done"}


def test_a_goal_key_from_0_9_still_unlocks_the_next_goal(db):
    from engine.agenda_manager import complete_session_agenda, seed_entity_agendas
    from engine.memory.schema import _connect
    from engine.memory_store import create_entity

    eid = create_entity("Zoë", "character", world_id="w")
    goals = [
        {"goal": "Guard them", "agenda_key": "protéger"},
        {"goal": "Leave", "agenda_key": "leave", "requires_agenda_key": "protéger"},
    ]
    seed_entity_agendas(eid, goals)
    conn = _connect()
    conn.execute("UPDATE agendas SET agenda_key = 'prot_ger' WHERE goal = 'Guard them'")
    conn.commit()
    conn.close()
    seed_entity_agendas(eid, goals)  # the world is read again on every start
    assert complete_session_agenda(7, eid, "leave", 3, world_id="w") is None
    assert complete_session_agenda(7, eid, "protéger", 3, world_id="w") == "Guard them"
    assert complete_session_agenda(7, eid, "leave", 4, world_id="w") == "Leave"


def test_undo_brings_back_the_value_before(db):
    from engine.memory_store import create_entity, delete_attribute, get_active_attributes, set_attribute

    eid = create_entity("Ren Carver", "character", world_id="w")
    for turn, home in ((2, "Saltmarsh"), (3, "Harrowgate")):
        set_attribute(eid, "knowledge.home", home, "str", source="analyst", session_id=11, turn_number=turn)
    undo = dict(session_id=11, world_id="w", restore_previous=True)
    assert delete_attribute(eid, "knowledge.home", **undo)
    assert get_active_attributes(eid, 11)["knowledge.home"] == "Saltmarsh"

    set_attribute(eid, "knowledge.pet", "a mule", "str", source="analyst", session_id=11, turn_number=3)
    assert delete_attribute(eid, "knowledge.pet", **undo)
    assert not get_active_attributes(eid, 11).get("knowledge.pet")
