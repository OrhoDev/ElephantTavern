"""Default session labels use character/world name plus scene."""

from api.init_runtime import (
    _compose_character_dm_session_label,
    _compose_session_label,
    _default_session_label_for_init,
)


class _Req:
    session_label = None
    user_character = "joh_persona"
    world = "jjk"
    scene = "Copy shop"


def test_compose_session_label():
    assert _compose_session_label("Kim Pine", "Copy shop") == "Kim Pine - Copy shop"
    assert _compose_session_label("", "Alley") == "Alley"


def test_compose_character_dm_session_label():
    assert _compose_character_dm_session_label("Late night", "Maki Zenin") == "Late night - Maki Zenin"
    assert _compose_character_dm_session_label("", "Choso") == "Choso"


def test_character_dm_label_uses_rp_and_character():
    target = {"name": "Maki Zenin", "character_id": "maki"}
    active = [target, {"name": "JOH PERSONA", "character_id": "joh_persona"}]
    req = _Req()
    req.session_label = "Late night"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=True,
        target_seed=target,
        target_char_id="maki",
    )
    assert label == "Late night - Maki Zenin"


def test_character_dm_label_without_rp_uses_character_only():
    target = {"name": "Maki Zenin", "character_id": "maki"}
    active = [target]
    label = _default_session_label_for_init(
        _Req(),
        active,
        is_character_dm=True,
        target_seed=target,
        target_char_id="maki",
    )
    assert label == "Maki Zenin"


def test_world_session_label_prefers_player_name_and_scene():
    active = [
        {"name": "Yuji Itadori", "character_id": "yuji"},
        {"name": "Megumi Fushiguro", "character_id": "megumi"},
    ]
    req = _Req()
    req.user_character = "yuji"
    req.scene = "Tokyo alley"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "Yuji Itadori - Tokyo alley"


def test_world_session_label_uses_explicit_player_label():
    active = [{"name": "Yuji Itadori", "character_id": "yuji"}]
    req = _Req()
    req.user_character = "yuji"
    req.user_character_label = "Jack Doyle"
    req.scene = "Second Cup"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "Jack Doyle - Second Cup"


def test_world_session_label_falls_back_to_world_without_player():
    req = _Req()
    req.user_character = ""
    req.scene = "Tokyo alley"
    label = _default_session_label_for_init(
        req,
        [],
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "JJK - Tokyo alley"
