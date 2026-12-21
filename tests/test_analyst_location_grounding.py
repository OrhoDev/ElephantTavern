"""Analyst location: structural commit gates (no word-matching proof)."""

from __future__ import annotations

from engine.analyst.validate import _location_extract_ungrounded, _turn_blob_for_location_grounding
from engine.location import analyst_location_corroborated, player_location_extract_is_actionable


def _player_ctx(scene: str = "Ember Market"):
    return {
        "scene": scene,
        "user_character": "Jordan Reed",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan"},
            {"name": "Ren Carver", "character_id": "ren"},
        ],
    }


def test_analyst_rejects_place_the_player_did_not_establish():
    ctx = _player_ctx("Ember Market")
    ctx["_turn_user_input"] = "Hey, Ren."
    turn = (
        "*We approach the bus.*\n"
        "Under the yellow streetlights, the idling ash wagon smells of diesel."
    )
    assert analyst_location_corroborated(
        ctx, "Jordan Reed", "Crossing Road", turn, is_player=True
    ) is False
    assert analyst_location_corroborated(
        ctx, "Ren Carver", "Bus stop", turn, is_player=False
    ) is False


def test_analyst_rejects_a_place_named_only_in_the_player_line():
    ctx = _player_ctx("Ember Market")
    ctx["_turn_user_input"] = "I walk to Crossing Road."
    assert analyst_location_corroborated(
        ctx, "Jordan Reed", "Crossing Road", "Cold air.", is_player=True
    ) is False


def test_analyst_accepts_a_place_this_turn_already_committed():
    from engine.location import commit_scene_move

    ctx = _player_ctx("Ember Market")
    ctx["turn_count"] = 4
    commit_scene_move(ctx, "Hospital")
    assert analyst_location_corroborated(
        ctx, "Jordan Reed", "Hospital", "", is_player=True
    ) is True


def test_analyst_rejects_fixture_door_even_with_travel_language():
    ctx = _player_ctx("Burger joint")
    turn = "*Jordan goes to the door.*"
    assert analyst_location_corroborated(ctx, "Jordan Reed", "Door", turn, is_player=True) is False


def test_analyst_rejects_restatement_of_live_scene():
    ctx = _player_ctx("Ember Market")
    turn = "Ren sips her coffee."
    assert analyst_location_corroborated(
        ctx, "Jordan Reed", "Ember Market", turn, is_player=True
    ) is False


def test_a_player_line_does_not_make_a_place_actionable():
    ctx = _player_ctx("Burger joint")
    assert player_location_extract_is_actionable(ctx, "Door", "Noted. Dig in.") is False
    assert player_location_extract_is_actionable(
        ctx, "Hospital", "I walk to the hospital."
    ) is False


def test_turn_blob_ignores_stale_history():
    ctx = _player_ctx("Ember Market")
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
        "entity": "Jordan Reed",
        "new_value": "Door",
    }
    ctx = _player_ctx("Burger joint")
    ctx["_turn_user_input"] = "Noted."
    ctx["_turn_narration"] = "Dig in."
    message = "<recent_history>Door</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is True


def test_location_extract_rejects_a_place_only_in_narration():
    """Narration prose does not ground location.current. A scene commit does."""
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jordan Reed",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Ember Market")
    ctx["_turn_user_input"] = "Hey, Ren."
    ctx["_turn_narration"] = "They reach the bus stop."
    message = "<recent_history>Ember Market</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is True


def test_location_extract_rejects_place_only_named_without_travel():
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jordan Reed",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Ember Market")
    ctx["_turn_user_input"] = "Hey, Ren."
    ctx["_turn_narration"] = "Ren mentions the bus stop while sipping coffee."
    message = "<recent_history>Ember Market</recent_history>"
    assert _location_extract_ungrounded(ext, ctx, message) is True


def test_location_extract_rejects_player_travel_prose():
    ext = {
        "type": "attribute",
        "attribute": "location.current",
        "entity": "Jordan Reed",
        "new_value": "Bus stop",
    }
    ctx = _player_ctx("Ember Market")
    ctx["_turn_user_input"] = "I walk to the bus stop."
    ctx["_turn_narration"] = "Cold air hits the group."
    assert _location_extract_ungrounded(ext, ctx, "") is True
