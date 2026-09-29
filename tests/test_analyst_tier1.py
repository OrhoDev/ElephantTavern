"""Tier-1 code-first analyst follow-ups: location dedupe, despawn inject."""

from engine.analyst import execute_analyst_pipeline
from engine.presence.despawn import maybe_inject_scene_despawn


def test_location_current_dropped_after_explicit_move_turn():
    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Scott Pilgrim", '
                '"attribute": "location.current", "new_value": "Gatehouse", "confidence": 0.8}'
                "]}",
                0,
                0,
                "",
            )
        raise AssertionError("validator should not run for location-only")

    ctx = {
        "scene": "Gatehouse",
        "turn_count": 5,
        "_explicit_location_move_turn": 5,
        "memory_session_id": "tier1-loc",
        "characters": [
            {
                "name": "Scott Pilgrim",
                "character_id": "scott",
                "state": {"location": {"current": "Gatehouse"}},
            }
        ],
    }
    out = execute_analyst_pipeline(
        "Scott Pilgrim: We walk to the Gatehouse.\nNarrator: You arrive at the Gatehouse.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    loc_rows = [
        e
        for e in out.get("extractions") or []
        if str(e.get("attribute") or "") == "location.current"
    ]
    assert len(loc_rows) == 1
    assert loc_rows[0].get("flag") == "scene_already_committed"
    assert loc_rows[0].get("committed") is False


def test_despawn_inject_when_extract_empty_and_prose_exit():
    ctx = {
        "scene": "The Diner",
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
            {
                "name": "Ramona Flowers",
                "character_id": "ramona",
                "state": {},
            },
        ],
    }
    msg = "Ramona Flowers turns and leaves the booth without a word."
    rows = maybe_inject_scene_despawn(msg, [], ctx)
    assert any(
        r.get("type") == "despawn_entity" and r.get("entity_id") == "ramona"
        for r in rows
    )


def test_no_despawn_inject_on_site_travel():
    ctx = {
        "scene": "Apartment",
        "session_locations": {"Gatehouse": {}},
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
            {"name": "Ramona Flowers", "character_id": "ramona", "state": {}},
        ],
    }
    msg = "We walk to the Gatehouse. Ramona storms out ahead."
    rows = maybe_inject_scene_despawn(msg, [], ctx)
    assert not any(r.get("type") == "despawn_entity" for r in rows)


def test_no_despawn_inject_for_name_not_on_roster():
    ctx = {
        "scene": "The Diner",
        "characters": [
            {"name": "Scott Pilgrim", "character_id": "scott", "state": {}},
        ],
    }
    msg = "Gideon Graves walks away into the night."
    rows = maybe_inject_scene_despawn(msg, [], ctx)
    assert not rows


def test_pipeline_despawn_inject_commits_when_allowed():
    calls: list[str] = []

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return '{"changes": []}', 0, 0, ""
        calls.append("validate")
        return '{"validations": []}', 0, 0, ""

    ctx = {
        "scene": "The Diner",
        "turn_count": 3,
        "memory_session_id": "tier1-despawn",
        "characters": [
            {
                "name": "Scott Pilgrim",
                "character_id": "scott",
                "state": {},
            },
            {
                "name": "Kim Pine",
                "character_id": "kim",
                "state": {},
            },
        ],
    }
    out = execute_analyst_pipeline(
        "Kim Pine slips out the back door.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    despawn = [
        e for e in out.get("extractions") or [] if e.get("type") == "despawn_entity"
    ]
    assert any(e.get("entity_id") == "kim" for e in despawn)
    assert calls == []
    bypass = out.get("validation_bypass") or {}
    assert bypass.get("validator_called") is False
