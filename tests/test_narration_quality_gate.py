"""Narrator quality gate retries (silent before user-visible failure)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from engine.pipeline.turn import TurnContextState


def _tc():
    return TurnContextState(
        user_input="hello",
        context={
            "session_prefs": {"narration_verbosity": "normal"},
            "characters": [],
            "system": "sys",
            "turn_count": 1,
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
        },
        diagnostics={},
    )


def _stages(tc):
    from engine.pipeline.turn_narration_stage import NarrationStages

    stage_host = MagicMock()
    stage_host.tc = tc
    stage_host.stream_events = None
    stages = NarrationStages.__new__(NarrationStages)
    stages.__dict__.update(stage_host.__dict__)
    stages._emit_stream_event = AsyncMock()  # type: ignore[method-assign]
    return stages


def test_narrator_quality_gate_retries_before_fail():
    tc = _tc()
    tc.turn_p_tokens = 0
    tc.turn_c_tokens = 0

    short = "Ren gives"
    long_ok = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while Kesh checks the toll ledger and stamps the last chit. "
        "Ash drifts over the booths; the crowd breathes; the night feels "
        "wide open beyond the wall."
    )
    calls = {"n": 0}

    async def fake_llm(_prompt, _system, _kw):
        calls["n"] += 1
        if calls["n"] < 3:
            raw = f'{{"narration": "{short}", "dialogue": []}}'
        else:
            raw = f'{{"narration": "{long_ok}", "dialogue": []}}'
        tc.response = raw
        from engine.llm_router.structured_output import parse_narration_response

        doc = parse_narration_response(raw, active_roster=[])
        if doc:
            stages._adopt_narration_document(doc, "structured")
        return raw, ""

    stages = _stages(tc)
    stages._narrator_llm_call = fake_llm  # type: ignore[method-assign]

    accepted, reason = asyncio.run(
        stages._narrator_with_quality_gate("prompt", "sys", {"json_schema": {}}, 8192)
    )

    assert accepted is True
    assert reason == ""
    assert calls["n"] == 3
    assert len(tc.diagnostics.get("narration_quality_retries") or []) == 2


def test_narrator_quality_gate_fails_after_max_attempts():
    tc = _tc()

    async def fake_llm(_prompt, _system, _kw):
        raw = '{"narration": "Ren gives", "dialogue": []}'
        tc.response = raw
        from engine.llm_router.structured_output import parse_narration_response

        doc = parse_narration_response(raw, active_roster=[])
        if doc:
            stages._adopt_narration_document(doc, "structured")
        return raw, ""

    stages = _stages(tc)
    stages._narrator_llm_call = fake_llm  # type: ignore[method-assign]

    accepted, reason = asyncio.run(
        stages._narrator_with_quality_gate("prompt", "sys", {"json_schema": {}}, 8192)
    )

    assert accepted is False
    assert reason == "below_min_chars"
    assert len(tc.diagnostics.get("narration_quality_retries") or []) == 3


def test_narrator_quality_gate_shows_prose_when_tags_cannot():
    from unittest.mock import patch

    tc = _tc()
    long_ok = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while Kesh checks the toll ledger and stamps the last chit. "
        "Ash drifts over the booths; the crowd breathes; the night feels "
        "wide open beyond the wall."
    )
    calls = 0

    async def fake_llm(prompt, _system, _kw):
        nonlocal calls
        calls += 1
        tc.response = long_ok
        return long_ok, ""

    stages = _stages(tc)
    stages._narrator_llm_call = fake_llm  # type: ignore[method-assign]

    with patch(
        "engine.narration_quality.narration_turn_acceptance",
        return_value=(False, "tagged_format_unparsed"),
    ):
        accepted, reason = asyncio.run(
            stages._narrator_with_quality_gate("prompt", "sys", {}, 8192)
        )

    assert accepted is True
    assert reason == ""
    assert calls == 1
    assert tc.diagnostics.get("narration_display_fallback") == "prose"
    assert tc.narration_segments and tc.narration_segments[0]["type"] == "narration"
    assert "Ren finishes the stall" in tc.final_output
