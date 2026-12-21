"""Roster name matching: whole name or whole token, never a letter substring."""

from engine.context.roster_labels import character_matches_user_token, get_active_character


def test_ice_token_resolves_to_ice_not_alice():
    ctx = {
        "characters": [
            {"name": "Alice", "character_id": "alice"},
            {"name": "Ice", "character_id": "ice_person"},
        ]
    }
    found = get_active_character(ctx, "ice")
    assert found["name"] == "Ice"
    assert character_matches_user_token(ctx["characters"][0], "ice") is False
    assert character_matches_user_token(ctx["characters"][1], "ice") is True


def test_kesh_token_matches_guild_officer_and_exact_name_wins():
    long_name = {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh"}
    exact = {"name": "Kesh", "character_id": "kesh_short"}
    # Longer name is first. A first-hit substring match would return it.
    ctx = {"characters": [long_name, exact]}
    assert get_active_character(ctx, "Kesh")["name"] == "Kesh"
    assert get_active_character({"characters": [long_name]}, "Kesh")["name"] == "Guild Officer Kesh"


def test_longest_token_match_wins_when_neither_name_is_exact():
    ctx = {
        "characters": [
            {"name": "Guild Officer Kesh", "character_id": "a"},
            {"name": "Senior Guild Officer Kesh", "character_id": "b"},
        ]
    }
    assert get_active_character(ctx, "Kesh")["name"] == "Senior Guild Officer Kesh"
