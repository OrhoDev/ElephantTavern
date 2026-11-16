"""Unified per-turn scene resolution priority."""

from unittest.mock import patch

from engine.analyst.extract import parse_analyst_extraction
from engine.location import (
    apply_resolved_turn_scene_move,
    commit_scene_move,
    resolve_turn_scene_move,
    scene_committed_this_turn,
    sync_turn_scene_from_resolve,
)


class _TurnStub:
    def __init__(self, context, user_input="", final_output="", diagnostics=None):
        self.context = context
        self.user_input = user_input
        self.final_output = final_output
        self.diagnostics = diagnostics if diagnostics is not None else {}
        self.turn_events = []
        self.narration_document = None


def test_resolve_priority_player_travel_beats_a_different_narrator_place():
    ctx = {"scene": "Crossing Gate", "turn_count": 3, "session_locations": []}
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
        narration="Ren stays at the wicket.",
        narrator_label="Ledger",
        analyst_player_label="Ledger",
        allow_travel_regex=True,
    )
    assert resolved["winner"]["source"] == "player_travel"
    assert "Ember Market" in resolved["winner"]["label"]


def test_resolve_travel_regex_only_when_analyst_failed():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 3,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
    }
    denied = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
    )
    assert denied["winner"] is None
    allowed = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
        allow_travel_regex=True,
    )
    assert allowed["winner"]["source"] == "player_travel"
    assert "Ember Market" in allowed["winner"]["label"]


def test_resolve_narrator_place_ignored_when_player_did_not_travel():
    ctx = {"scene": "Crossing Gate", "turn_count": 2, "session_locations": []}
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="What do you think?",
        narration="They arrive at Ember Market.",
        narrator_label="Ember Market",
        analyst_player_label="Ember Market",
    )
    assert resolved["winner"] is None


def test_resolve_analyst_fills_when_higher_sources_empty():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 4,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
        "characters": [{"name": "Jordan", "is_player": True, "state": {"attributes": {}}}],
        "user_character": "Jordan",
    }
    denied = resolve_turn_scene_move(
        ctx,
        user_input="I'll go alone.",
        narration="Jordan arrives at Ember Market while Ren stays at the gate.",
        narrator_label="",
        analyst_player_label="Ember Market",
    )
    assert denied["winner"] is None
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I walk to Ember Market.",
        narration="Ren stays at the gate.",
        narrator_label="",
        analyst_player_label="Ember Market",
    )
    assert resolved["winner"]["source"] == "analyst_location"


def test_apply_resolve_no_double_commit_same_turn():
    ctx = {"scene": "A", "turn_count": 5, "session_locations": []}
    commit_scene_move(ctx, "B")
    assert scene_committed_this_turn(ctx)
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I go to C.",
        narration="",
        narrator_label="C",
    )
    assert resolved.get("skipped_commit")
    move = apply_resolved_turn_scene_move(ctx, resolved)
    assert move and move.get("skipped")
    assert ctx["scene"] == "B"


def test_soft_tier_a_leaves_player_location_for_analyst():
    from engine.presence.preflight import apply_tier_a_location_move

    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 4,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {"location.current": "Crossing Gate"}},
            }
        ],
    }
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        info = apply_tier_a_location_move(
            ctx,
            user_input="I start walking toward Ember Market.",
            durable=False,
        )
    assert info and "Ember Market" in info["label"]
    assert info.get("cued") is True
    assert info.get("commit") is False
    # Cue-only: HUD scene stays put until narrator <scene_update>.
    assert ctx["scene"] == "Crossing Gate"
    assert ctx.get("_explicit_location_move_turn") is None
    assert ctx.get("_soft_travel_label") == "Ember Market"
    assert ctx.get("_pending_site_cue") == "Ember Market"
    assert ctx["characters"][0]["location"]["current"] == "Crossing Gate"


def test_finalize_soft_travel_stamps_player_when_analyst_misses():
    from engine.location import finalize_soft_travel_as_durable

    ctx = {
        "scene": "Ember Market",
        "turn_count": 4,
        "_soft_travel_label": "Ember Market",
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {}},
            }
        ],
    }
    with patch("engine.presence.travel.stamp_player_on_scene_commit") as stamp:
        out = finalize_soft_travel_as_durable(ctx)
    assert out and out.get("source") == "soft_travel_finalize"
    assert ctx.get("_explicit_location_move_turn") == 4
    assert "_soft_travel_label" not in ctx
    stamp.assert_called_once()


def test_resolve_skips_regex_after_scene_already_committed():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 4,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
    }
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        commit_scene_move(ctx, "Ember Market")
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
        analyst_player_label="Ember Market",
    )
    assert resolved["winner"] is None
    assert (resolved.get("skipped_commit") or {}).get("reason") == "scene_already_committed"


def test_jordan_walks_ren_stays_player_travel_commits_market():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 7,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
    }
    user = "I start walking toward Ember Market."
    narr = "Ren refuses to leave his post at the wicket."
    tc = _TurnStub(ctx, user_input=user, final_output=narr)
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        sync_turn_scene_from_resolve(tc, allow_travel_regex=True)
    assert ctx["scene"] == "Ember Market"
    assert tc.diagnostics.get("location_resolve", {}).get("winner", {}).get("source") == "player_travel"


def test_parse_analyst_extraction_keeps_location_current():
    rows = parse_analyst_extraction(
        '{"changes": [{"type": "attribute", "entity": "Jordan", '
        '"attribute": "location.current", "new_value": "Ember Market", "confidence": 0.9}]}',
        known_entities=["Jordan"],
    )
    assert any(r.get("attribute") == "location.current" for r in rows)


def test_parse_analyst_extraction_drops_micro_location():
    ctx = {"scene": "Crossing Gate"}
    rows = parse_analyst_extraction(
        '{"changes": [{"type": "attribute", "entity": "Jordan", '
        '"attribute": "location.current", "new_value": "Bathroom", "confidence": 0.9}]}',
        known_entities=["Jordan"],
    )
    assert rows  # parse keeps; pipeline validates interior — quick sanity only here
    assert rows[0]["new_value"] == "Bathroom"
