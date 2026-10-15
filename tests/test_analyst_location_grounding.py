"""Analyst location: structural commit gates (no word-matching proof)."""

from __future__ import annotations

from engine.analyst.validate import _location_extract_ungrounded, _turn_blob_for_location_grounding
from engine.location import analyst_location_corroborated, player_location_extract_is_actionable


def _player_ctx(scene: str = "Second Cup"):
    return {
        "scene": scene,
        "user_character": "Jack Doyle",
        "characters": [
            {"name": "Jack Doyle", "character_id": "jack"},
            {"name": "Kim Pine", "character_id": "kim"},
        ],
    }


def test_analyst_accepts_label_not_spelled_in_prose():
    ctx = _player_ctx("Second Cup")
    turn = (
        "*We approach the bus.*\n"
        "Under the yellow streetlights, the idling TTC bus smells of diesel."
    )
    assert analyst_location_corroborated(
        ctx, "Jack Doyle", "Bloor Street", turn, is_player=True
    ) is True
    assert analyst_location_corroborated(
        ctx, "Kim Pine", "Bus stop", turn, is_player=False
    ) is True


def test_analyst_rejects_fixture_door_even_with_travel_language():
    ctx = _player_ctx("Burger joint")
    turn = "*Jack goes to the door.*"
    assert analyst_location_corroborated(ctx, "Jack Doyle", "Door", turn, is_player=True) is False


def test_analyst_rejects_restatement_of_live_scene():
    ctx = _player_ctx("Second Cup")
    turn = "Kim sips her coffee."
    assert analyst_location_corroborated(
        ctx, "Jack Doyle", "Second Cup", turn, is_player=True
    ) is False


def test_tier_a_still_requires_travel_prose_for_hud():
    """Tier-A / resolve path keeps regex travel proof (separate from analyst)."""
    ctx = _player_ctx("Burger joint")
    assert player_location_extract_is_actionable(ctx, "Door", "Noted. Dig in.") is False


def test_turn_blob_ignores_stale_history():
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "Stay here."
    ctx["_turn_narration"] = "The café is quiet."
    message = "<recent_history>Bus stop</recent_history>"
    blob = _turn_blob_for_location_grounding(ctx, message)
    assert "Bus stop" not in blob
    assert "Stay here" in blob


def test_location_extract_ungrounded_fixture_not_history():
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jack Doyle",
        "new_value": "Door",
    }
    ctx = _player_ctx("Burger joint")
    ctx["_turn_user_input"] = "Noted."
    ctx["_turn_narration"] = "Dig in."
    message = "<recent_history>Door</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is True


def test_location_extract_allows_semantic_label_without_words_in_turn():
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jack Doyle",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "*We approach the bus.*"
    ctx["_turn_narration"] = "Cold air hits the group."
    message = "<recent_history>Second Cup</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is False
