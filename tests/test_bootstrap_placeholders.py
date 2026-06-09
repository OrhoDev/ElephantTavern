"""Bootstrap opening lines expand SillyTavern-style placeholders."""

from api import _derive_bootstrap_messages


class _FakeState:
    world_name = "dm_test"
    world_rules = {}


def test_bootstrap_first_message_expands_user_and_char():
    target = {
        "name": "Jack Doyle",
        "character_id": "jack_doyle",
        "first_message": '*Jack looked up.* "{{user}}, what\'s up?"',
    }
    out = _derive_bootstrap_messages(
        state=_FakeState(),
        standalone_mode=True,
        is_character_dm=True,
        target_seed=target,
        user_display_name="Alex",
    )
    msg = out["character_first_message"]
    assert "Alex" in msg
    assert "{{user}}" not in msg
    assert "{{char}}" not in msg
    assert out["character_first_speaker"] == "Jack Doyle"
