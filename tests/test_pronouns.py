"""A person's pronouns come from the card, never from a name or a guess."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.pronouns import pronoun_line, pronouns_of


@pytest.mark.parametrize("card,expected", [
    ({"pronouns": " ze/hir "}, "ze/hir"),
    ({"pronouns": "they/them", "gender": "woman"}, "they/them"),
    ({"gender": "Nonbinary"}, "they/them"),
    ({"gender": "woman"}, "she/her"),
    ({"gender": "he/they"}, "he/they"),
    ({"gender": "a mystery"}, ""),
    ({"name": "Mary", "personality": "She is kind. Her brother says he saw her."}, ""),
    (None, ""),
])
def test_the_card_says_it_and_nothing_else_does(card, expected):
    assert pronouns_of(card) == expected


def _context() -> dict:
    return {
        "characters": [{"name": "Mira", "pronouns": "she/her"}, {"name": "Ren Carver"}],
        "state_manager": SimpleNamespace(characters={
            "kesh": {"name": "Guild Officer Kesh", "pronouns": "he/him"},
            "pell": {"name": "Pell Dray", "gender": "nonbinary"},
            "oda": {"name": "Oda Vell", "pronouns": "she/her"},
        }),
    }


def test_only_people_who_are_named_are_listed():
    text = "Pell Dray sold the scale to Guild Officer Kesh, and Ren Carver saw it."
    assert pronoun_line(_context(), text) == "Pronouns: Guild Officer Kesh he/him; Pell Dray they/them."
    assert pronoun_line(_context(), text, extra=["Mira"], skip=["pell dray"]) == (
        "Pronouns: Mira she/her; Guild Officer Kesh he/him."
    )
    assert pronoun_line(_context(), "Nobody is here.") == pronoun_line(None, text) == ""


def test_the_writers_of_notes_and_news_are_told(monkeypatch):
    from engine.analyst.extract import build_extractor_prompt

    _system, prompt, _fit = build_extractor_prompt(
        "Pell Dray hid the ledger.", "{}", roster=["Mira"], extract_context=_context(),
    )
    assert "Pronouns: Mira she/her; Pell Dray they/them." in prompt.split("Message:")[1]


@pytest.mark.parametrize("line,expected", [
    ("Gender: nonbinary\nTall and quiet.", {"gender": "nonbinary"}),
    ('[Character("Ash")\nPronouns("they/them")\nPersonality("calm")]', {"pronouns": "they/them"}),
    ("**Sex:** Female", {"gender": "Female"}),
    ("They changed the gender: a long tale.", {}),
    ("A person without any such line.", {}),
])
def test_an_imported_card_keeps_what_it_states(line, expected):
    from engine.card_ingestor import stated_pronouns

    assert stated_pronouns(line) == expected


def test_a_quote_is_given_to_the_person_with_that_pronoun():
    from engine.narration_panels.tagged_prose_repair import _bind_pronoun, _pronoun_bucket

    ash, mira = {"name": "Ash", "pronouns": "they/them"}, {"name": "Mira", "gender": "woman"}
    assert _bind_pronoun("they", [ash, mira]) == "Ash"
    assert _bind_pronoun("she", [ash, mira]) == "Mira"
    assert _pronoun_bucket({"name": "X", "pronouns": "ze/hir", "personality": "He is he. He."}) == ""
