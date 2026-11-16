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


def test_analyst_rejects_place_the_player_did_not_establish():
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "Hey, Kim."
    turn = (
        "*We approach the bus.*\n"
        "Under the yellow streetlights, the idling TTC bus smells of diesel."
    )
    assert analyst_location_corroborated(
        ctx, "Jack Doyle", "Bloor Street", turn, is_player=True
    ) is False
    assert analyst_location_corroborated(
        ctx, "Kim Pine", "Bus stop", turn, is_player=False
    ) is False


def test_analyst_accepts_place_the_player_line_established():
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "I walk to Bloor Street."
    assert analyst_location_corroborated(
        ctx, "Jack Doyle", "Bloor Street", "Cold air.", is_player=True
    ) is True


def test_analyst_accepts_place_established_in_narration():
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "Alright, let's go."
    ctx["_turn_narration"] = "They walk to Bloor Street."
    assert analyst_location_corroborated(
        ctx, "Jack Doyle", "Bloor Street", "", is_player=True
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


def test_location_extract_accepts_place_established_in_narration():
    """Narration travel language grounds location.current (not player text alone)."""
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jack Doyle",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "Hey, Kim."
    ctx["_turn_narration"] = "They reach the bus stop."
    message = "<recent_history>Second Cup</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is False


def test_location_extract_rejects_place_only_named_without_travel():
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jack Doyle",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "Hey, Kim."
    ctx["_turn_narration"] = "Kim mentions the bus stop while sipping coffee."
    message = "<recent_history>Second Cup</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is True


def test_location_extract_allows_player_travel():
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jack Doyle",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Second Cup")
    ctx["_turn_user_input"] = "I walk to the bus stop."
    ctx["_turn_narration"] = "Cold air hits the group."
    assert _location_extract_ungrounded(ext, ctx, "") is False
