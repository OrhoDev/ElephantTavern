"""Narrator scene_update mints an acceptable named site the catalog never listed."""

from engine.context import create_context
from engine.location.narrator_scene import apply_narrator_scene_update
from engine.location.resolve import _canonical_narrator_label
from engine.state_manager import StateManager


def test_unknown_scene_label_skipped_when_index_nonempty():
    sm = StateManager(world_name="standalone")
    sm.locations = [{"id": "testing-grounds", "name": "Testing grounds", "parent": None}]
    ctx = create_context(
        sm,
        characters=[],
        user_character="jordan",
        scene="Testing grounds",
        mode="api",
    )
    assert _canonical_narrator_label("The Moon Palace", ctx) == ""
    diag = {}
    out = apply_narrator_scene_update(ctx, label="The Moon Palace", diagnostics=diag)
    assert out and not out.get("skipped")
    assert ctx.get("scene") == "The Moon Palace"
