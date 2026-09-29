"""Safety-net scene sync runs only when analyst did not commit location."""

from engine.location_context import (
    extractions_committed_location,
    infer_scene_label_from_story_prose,
    try_narrator_scene_safety_net,
)


def test_extractions_committed_location_detects_attribute():
    rows = [
        {
            "type": "attribute",
            "attribute": "location.current",
            "committed": True,
        }
    ]
    assert extractions_committed_location(rows) is True
    assert extractions_committed_location([]) is False


def test_infer_scene_outdoor_cue_from_indoor_frame():
    ctx = {"scene": "Kim's Apartment", "session_locations": {}}
    label = infer_scene_label_from_story_prose(
        narration="You step onto the sidewalk; cold gray air wraps the street.",
        context=ctx,
    )
    assert label


def test_safety_net_skipped_when_analyst_committed():
    ctx = {"scene": "Kim's Apartment"}
    out = try_narrator_scene_safety_net(
        ctx,
        narration="Sidewalk cold.",
        analyst_committed_location=True,
    )
    assert out is None


def test_safety_net_skipped_when_location_locked():
    ctx = {
        "scene": "Kim's Apartment",
        "session_prefs": {"lock_location": True},
    }
    out = try_narrator_scene_safety_net(
        ctx,
        narration="You step onto the sidewalk; cold gray air on the street.",
        analyst_committed_location=False,
    )
    assert out and out.get("skipped") and out.get("reason") == "location_locked"


def test_safety_net_does_not_infer_bar_from_dialogue_idiom():
    ctx = {
        "scene": "Garage",
        "characters": [{"name": "Jack", "state": {"attributes": {"location.current": "Garage"}}}],
        "session_locations": {},
    }
    out = try_narrator_scene_safety_net(
        ctx,
        narration=(
            "Stephen rubs his temples in the garage. "
            'Stephen Stills: "It\'s a low bar, Jack."'
        ),
        analyst_committed_location=False,
    )
    assert out is None
    assert ctx.get("scene") == "Garage"


def test_safety_net_commits_when_prose_moves_outdoors():
    ctx = {
        "scene": "Kim's Apartment",
        "characters": [
            {
                "name": "Alex",
                "state": {"attributes": {"location.current": "Kim's Apartment"}},
            }
        ],
        "session_locations": {},
    }
    out = try_narrator_scene_safety_net(
        ctx,
        user_input="I go outside.",
        narration="Cold air on the sidewalk under gray February sky.",
        analyst_committed_location=False,
    )
    assert out and out.get("source") == "safety_net"
    assert str(ctx.get("scene") or "").strip() != "Kim's Apartment"
