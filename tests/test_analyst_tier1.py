"""Tier-1 code-first analyst follow-ups: location dedupe, no prose despawn."""

from engine.analyst import execute_analyst_pipeline


def test_location_current_dropped_after_explicit_move_turn():
    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": ['
                '{"type": "attribute", "entity": "Mira Ashford", '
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
                "name": "Mira Ashford",
                "character_id": "mira",
                "state": {"location": {"current": "Gatehouse"}},
            }
        ],
    }
    out = execute_analyst_pipeline(
        "Mira Ashford: We walk to the Gatehouse.\nNarrator: You arrive at the Gatehouse.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    loc_rows = [
        e
        for e in out.get("extractions") or []
        if str(e.get("attribute") or "") == "location.current"
    ]
    assert not any(e.get("committed") for e in loc_rows)


def test_exit_prose_does_not_inject_despawn():
    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return '{"changes": []}', 0, 0, ""
        return '{"validations": []}', 0, 0, ""

    samples = (
        "Ren Carver slips out the back door.",
        "Ren and I watch them leave.",
        "Sera's boots are already pivoting toward the exit.",
        'Just...leave it? I stare at Ren.',
    )
    for msg in samples:
        ctx = {
            "scene": "Ember Market",
            "turn_count": 3,
            "memory_session_id": "tier1-no-despawn",
            "characters": [
                {"name": "Jordan Reed", "character_id": "jordan_reed", "state": {}},
                {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
                {"name": "Sera Voss", "character_id": "sera_voss", "state": {}},
            ],
            "user_character": "jordan_reed",
            "_turn_user_input": msg,
            "_turn_narration": msg,
        }
        out = execute_analyst_pipeline(msg, ctx, ask_fn, persist_changes=False)
        despawn = [
            e for e in out.get("extractions") or [] if e.get("type") == "despawn_entity"
        ]
        assert not despawn, msg
