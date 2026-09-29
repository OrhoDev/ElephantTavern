"""Unit tests for scene commit boundary helpers."""

from unittest.mock import patch

from engine.presence.boundary import (
    apply_player_location_follow,
    apply_scene_side_effects,
)


def _player_context(scene: str = "Diner", player: str = "Jordan") -> dict:
    return {
        "scene": scene,
        "user_character": player,
        "characters": [
            {
                "name": player,
                "location": {"current": scene},
                "state": {},
            }
        ],
    }


@patch("engine.presence.boundary.after_scene_commit")
def test_apply_scene_side_effects_calls_after_commit_once(mock_after):
    mock_after.return_value = {"encounter": {"applied": False}}
    ctx = {"scene": "Street"}
    move = {"label": "Market", "previous": "Street"}
    out = apply_scene_side_effects(ctx, source="regex_tier_a", move_info=move)
    assert out == mock_after.return_value
    assert ctx["_scene_commit_source"] == "regex_tier_a"
    mock_after.assert_called_once_with(
        ctx, previous="Street", source="regex_tier_a"
    )


@patch("engine.presence.boundary.after_scene_commit")
@patch("engine.location_context.commit_scene_move")
def test_apply_player_location_follow_player_only(mock_commit, mock_after):
    mock_commit.return_value = {"label": "Video Store", "previous": "Diner"}
    mock_after.return_value = {"encounter": {"applied": False}}
    ctx = _player_context("Diner")
    with patch(
        "engine.context.runtime.is_session_player",
        return_value=True,
    ):
        out = apply_player_location_follow(ctx, "Jordan", "Video Store")
    assert out == mock_after.return_value
    mock_commit.assert_called_once()
    mock_after.assert_called_once_with(
        ctx, previous="Diner", source="analyst"
    )


@patch("engine.presence.boundary.after_scene_commit")
@patch("engine.location_context.commit_scene_move")
def test_apply_player_location_follow_skips_npc(mock_commit, mock_after):
    ctx = _player_context("Diner")
    with patch(
        "engine.context.runtime.is_session_player",
        return_value=False,
    ):
        assert apply_player_location_follow(ctx, "Ren", "Video Store") is None
    mock_commit.assert_not_called()
    mock_after.assert_not_called()
