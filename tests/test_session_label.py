"""Default session labels use character/world name plus scene."""

from api.init_runtime import (
    _compose_character_dm_session_label,
    _compose_session_label,
    _default_session_label_for_init,
)


class _Req:
    session_label = None
    user_character = "jordan_persona"
    world = "ashfall_crossing"
    scene = "Crossing Gate"


def test_compose_session_label():
    assert _compose_session_label("Ren Carver", "Crossing Gate") == "Ren Carver - Crossing Gate"
    assert _compose_session_label("", "Alley") == "Alley"


def test_compose_character_dm_session_label():
    assert _compose_character_dm_session_label("Late night", "Guild Officer Kesh") == "Late night - Guild Officer Kesh"
    assert _compose_character_dm_session_label("", "Ren Carver") == "Ren Carver"


def test_character_dm_label_uses_rp_and_character():
    target = {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh"}
    active = [target, {"name": "JORDAN PERSONA", "character_id": "jordan_persona"}]
    req = _Req()
    req.session_label = "Late night"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=True,
        target_seed=target,
        target_char_id="guild_officer_kesh",
    )
    assert label == "Late night - Guild Officer Kesh"


def test_character_dm_label_without_rp_uses_character_only():
    target = {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh"}
    active = [target]
    label = _default_session_label_for_init(
        _Req(),
        active,
        is_character_dm=True,
        target_seed=target,
        target_char_id="guild_officer_kesh",
    )
    assert label == "Guild Officer Kesh"


def test_world_session_label_prefers_player_name_and_scene():
    active = [
        {"name": "Jordan Reed", "character_id": "jordan_reed"},
        {"name": "Ren Carver", "character_id": "ren_carver"},
    ]
    req = _Req()
    req.user_character = "jordan_reed"
    req.scene = "Caldera Rim"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "Jordan Reed - Caldera Rim"


def test_world_session_label_uses_explicit_player_label():
    active = [{"name": "Jordan Reed", "character_id": "jordan_reed"}]
    req = _Req()
    req.user_character = "jordan_reed"
    req.user_character_label = "Jordan Reed"
    req.scene = "Ember Market"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "Jordan Reed - Ember Market"


def test_world_session_label_falls_back_to_world_without_player():
    req = _Req()
    req.user_character = ""
    req.scene = "Caldera Rim"
    label = _default_session_label_for_init(
        req,
        [],
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "Ashfall Crossing - Caldera Rim"
