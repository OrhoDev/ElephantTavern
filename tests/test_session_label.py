"""Default session labels use character display names."""

from api import _character_display_name, _default_session_label_for_init


class _Req:
    session_label = None
    user_character = "joh_persona"
    world = "jjk"


def test_character_dm_label_uses_target_name():
    target = {"name": "Maki Zenin", "character_id": "maki"}
    active = [target, {"name": "JOH PERSONA", "character_id": "joh_persona"}]
    label = _default_session_label_for_init(
        _Req(),
        active,
        is_character_dm=True,
        target_seed=target,
        target_char_id="maki",
    )
    assert label == "Maki Zenin"


def test_world_session_label_uses_pc_name():
    active = [
        {"name": "Yuji Itadori", "character_id": "yuji"},
        {"name": "Megumi Fushiguro", "character_id": "megumi"},
    ]
    req = _Req()
    req.user_character = "yuji"
    label = _default_session_label_for_init(
        req,
        active,
        is_character_dm=False,
        target_seed=None,
        target_char_id="",
    )
    assert label == "JJK: Yuji Itadori"
