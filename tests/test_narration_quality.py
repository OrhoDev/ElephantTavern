"""Narrator turn acceptance (min chars, salvage, truncated JSON)."""

from engine.narration_quality import narration_turn_acceptance


def _ctx_normal():
    return {"session_prefs": {"narration_verbosity": "normal"}}


def test_kim_gives_fails_normal_tier():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="Ren gives",
        raw_response='{"narration": "Ren gives", "dialogue": []}',
        structured_diag={"mode": "repair_fallback"},
    )
    assert ok is False
    assert reason == "below_min_chars"


def test_complete_paragraph_passes():
    prose = (
        "Ren finishes the riff and grins at the band. The room settles into a "
        "warm hum of applause while Mira adjusts his bass strap and checks the "
        "set list taped to the amp. Amps hum; the crowd breathes; the night feels "
        "wide open outside the venue doors."
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=prose,
        raw_response='{"narration": "...", "dialogue": []}',
        parse_diag={"mode": "structured_spliced"},
        structured_diag={"mode": "structured"},
    )
    assert ok is True
    assert reason == ""


def test_truncated_json_fails():
    raw = '{"narration": "Ren delivers a single'
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="Ren delivers a single",
        raw_response=raw,
    )
    assert ok is False
    assert reason == "truncated_json"


def test_empty_narration_parse_error():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="",
        parse_diag={"error": "empty_narration"},
    )
    assert ok is False
    assert reason == "empty_narration"


def test_long_provider_error_is_not_accepted_as_prose():
    raw = (
        "[All providers failed for task 'narrator']\n"
        "Skipped: anthropic (not configured); openai (not configured); "
        + ("the night bell hasn't rung yet. " * 20)
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=raw,
        raw_response=raw,
    )
    assert ok is False
    assert reason == "provider_error"


def test_prose_incomplete_short_fragment():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="Ren gives",
        raw_response="plain prose Ren gives",
    )
    assert ok is False
    assert reason in ("below_min_chars", "prose_incomplete")


def test_plain_prose_passes_quality_gate_without_structured_diag():
    prose = (
        "Ren finishes the riff and grins at the band. The room settles into a "
        "warm hum of applause while Mira adjusts his bass strap and checks the "
        "set list taped to the amp. Amps hum; the crowd breathes; the night feels "
        "wide open outside the venue doors."
    )
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=prose,
        raw_response=prose,
        parse_diag={"source": "plain_prose"},
    )
    assert ok is True
    assert reason == ""


def test_safety_meta_leak_rejected():
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output="User Safety: safeResponse Safety: safe",
        raw_response="User Safety: safe\nResponse Safety: safe",
    )
    assert ok is False
    assert reason == "safety_meta_leak"


def test_above_max_chars_clamped_not_rejected():
    from engine.narration_pacing import narration_max_chars, truncate_prose_to_max_chars

    prose = "x" * 1201
    cap = narration_max_chars(_ctx_normal())
    trimmed = truncate_prose_to_max_chars(prose, cap)
    assert len(trimmed) <= cap
    ok, reason = narration_turn_acceptance(
        _ctx_normal(),
        final_output=trimmed,
        raw_response=trimmed,
        parse_diag={"mode": "structured_spliced"},
        structured_diag={"mode": "structured"},
    )
    assert ok is True
    assert reason == ""
