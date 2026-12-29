"""Studio "create" never writes over a card that is already in the library."""

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.studio import library_manager, world_authoring


@pytest.fixture
def library(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    (worlds / "standalone").mkdir(parents=True)
    for mod in (authoring_mod, cs, library_manager, world_authoring):
        monkeypatch.setattr(mod, "WORLDS_DIR", worlds)
    return tmp_path / "library"


def _save(key, character, **flags):
    from api.routers.studio import StudioCharacterSaveBody, studio_save_character

    body = StudioCharacterSaveBody(
        world_id="standalone", char_key=key, character={"type": "character", **character}, **flags
    )
    return studio_save_character(body)["char_key"]


def test_create_with_a_taken_name_keeps_the_existing_card(library):
    assert _save("mira", {"name": "Mira", "personality": "Pages of work"}, create=True) == "mira"
    assert _save("mira", {"name": "Mira", "personality": ""}, create=True) == "mira_2"
    assert cs.load_library_character("mira")["personality"] == "Pages of work"


def test_names_without_latin_letters_get_their_own_cards(library):
    keys = [_save("character", {"name": name}, create=True) for name in ("Мира", "美咲")]
    assert len(set(keys)) == 2
    assert [cs.load_library_character(k)["name"] for k in keys] == ["Мира", "美咲"]


def test_saving_an_existing_card_still_updates_it(library):
    _save("mira", {"name": "Mira", "personality": "old"}, create=True)
    assert _save("mira", {"name": "Mira", "personality": "new"}) == "mira"
    assert cs.load_library_character("mira")["personality"] == "new"
    assert cs.list_library_character_ids() == ["mira"]
