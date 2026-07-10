"""Session scene label sanitization."""

from api.init_runtime import sanitize_session_scene


class _FakeState:
    def __init__(self, config=None, world_rules=None):
        self.config = config or {}
        self.world_rules = world_rules or {}


def test_sanitize_rejects_intro_prose():
    intro = "Ash drifts over the crossing. The night bell hasn't rung yet."
    state = _FakeState(
        config={"default_scene": "Crossing Gate", "world_name": "Ashfall Crossing"},
        world_rules={"intro_message": intro},
    )
    assert sanitize_session_scene(intro, state) == "Crossing Gate"


def test_sanitize_keeps_short_place_name():
    state = _FakeState(config={"default_scene": "Crossing Gate"})
    assert sanitize_session_scene("Ember Market", state) == "Ember Market"
