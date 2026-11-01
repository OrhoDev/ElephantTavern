"""Narrator-owned macro scene updates (JSON field and scene_update tag)."""

from unittest.mock import patch

from engine.location.narrator_scene import (
    apply_narrator_scene_update,
    resolve_and_apply_narrator_scene,
    scene_label_from_narration_document,
    scene_label_from_raw_response,
)


def test_scene_label_from_document_and_tag():
    assert scene_label_from_narration_document({"scene_update": "  Park  "}) == "Park"
    assert scene_label_from_narration_document({"scene": "Alley"}) == "Alley"
    assert scene_label_from_narration_document({"scene_update": "none"}) == ""
    raw = 'Prose here.\n<scene_update>Bus Stop</scene_update>'
    assert scene_label_from_raw_response(raw) == "Bus Stop"


def test_resolve_and_apply_prefers_document_over_tag():
    ctx = {"scene": "Home", "state_manager": type("SM", (), {"locations": []})()}
    events = []
    diag = {}
    with patch("engine.location.narrator_scene.apply_narrator_scene_update") as mock_apply:
        mock_apply.return_value = {"label": "Park"}
        resolve_and_apply_narrator_scene(
            ctx,
            narration_document={"scene_update": "Park"},
            raw_response="<scene_update>Other</scene_update>",
            turn_events=events,
            diagnostics=diag,
        )
        mock_apply.assert_called_once()
        assert mock_apply.call_args.kwargs["label"] == "Park"


class _SM:
    def __init__(self):
        self.characters = {}
        self.world_name = "test"
        self.locations = []


def test_scene_update_ignored_when_player_did_not_travel():
    ctx = {
        "scene": "Home",
        "_turn_user_input": "Hey, Kim.",
        "state_manager": _SM(),
        "characters": [],
    }
    diag = {}
    out = apply_narrator_scene_update(ctx, label="Video Store", diagnostics=diag)
    assert out and out.get("reason") == "player_did_not_travel"
    assert ctx["scene"] == "Home"


def test_scene_update_applies_when_player_walks_there():
    ctx = {
        "scene": "Home",
        "_turn_user_input": "I walk to the video store.",
        "user_character": "Jack Doyle",
        "characters": [{"name": "Jack Doyle", "state": {}, "location": {"current": "Home"}}],
        "state_manager": _SM(),
        "session_locations": [{"name": "Home"}, {"name": "Video Store"}],
    }
    diag = {}
    out = apply_narrator_scene_update(ctx, label="Video Store", diagnostics=diag)
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Video Store"


def test_apply_respects_location_lock():
    ctx = {}
    diag = {}
    with patch("engine.session_locks.is_location_locked", return_value=True):
        out = apply_narrator_scene_update(ctx, label="Elsewhere", diagnostics=diag)
    assert out and out.get("skipped") is True
    assert diag.get("narrator_scene_update", {}).get("reason") == "location_locked"
