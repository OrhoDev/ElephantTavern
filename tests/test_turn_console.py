"""Turn console dump helpers."""

from engine import turn_console


def test_turn_console_disabled_under_pytest(monkeypatch):
    monkeypatch.delenv("TURN_CONSOLE", raising=False)
    # PYTEST_CURRENT_TEST is set while tests run.
    assert turn_console.turn_console_enabled() is False


def test_turn_console_formats_core_fields(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    lines = turn_console.format_turn_console_lines(
        user_input='I say "hi."',
        narration='Ren nodded. [[D1:Ren]]',
        diagnostics={
            "dpr": {"mode": "social"},
            "turn_tokens": {"prompt": 100, "completion": 40},
            "stage_timing_ms": {"total_ms": 900},
            "llm_stages": {
                "referee": False,
                "intent": False,
                "narrator": True,
                "analyst": False,
            },
            "llm_routes": [
                {
                    "stage": "narrator",
                    "provider": "anthropic",
                    "model": "claude-sonnet-4-5",
                    "fallback_used": False,
                }
            ],
            "memory_retrieval": {
                "mode": "rrf",
                "hit_count": 1,
                "bm25_candidates": 2,
                "semantic_candidates": 1,
                "fused_count": 1,
                "query_preview": "hi",
                "hits": [
                    {
                        "turn_number": 3,
                        "source": "episodic",
                        "snippet": "Earlier they sat in the car.",
                    }
                ],
            },
            "analyst_skip": {"skipped": True, "reason": "continuation_turn"},
            "analyst_material": {"hit": False, "reason": "stable_turn"},
            "analyst_pipeline": {"skipped": True},
        },
        result={"turn_count": 4, "narration_text": "Ren nodded."},
    )
    blob = "\n".join(lines)
    assert "TURN #4" in blob
    assert "mode=social" in blob
    assert "100P/40C" in blob
    assert "narrator=anthropic/claude-sonnet-4-5" in blob
    assert "Ren nodded" in blob
    assert "hits=1" in blob
    assert "continuation_turn" in blob


def test_turn_console_shows_narrator_raw_when_different(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    lines = turn_console.format_turn_console_lines(
        user_input="Hi.",
        narration="<Ren Carver>One line.</Ren Carver>",
        diagnostics={
            "dpr": {"mode": "social"},
            "raw_response": '<Ren Carver>A.</Ren Carver><Ren Carver>B.</Ren Carver>',
            "stage_timing_ms": {"total_ms": 1},
            "llm_stages": {"narrator": True},
        },
        result={"turn_count": 1, "narration_text": "<Ren Carver>One line.</Ren Carver>"},
    )
    blob = "\n".join(lines)
    assert "narrator raw:" in blob
    assert "narration (canonical):" in blob
    assert "<Ren Carver>A.</Ren Carver><Ren Carver>B." in blob


def test_deferred_analyst_console_block(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    lines = turn_console.format_turn_console_lines(
        diagnostics={
            "analyst_skip": {"skipped": False, "reason": "analyst_enabled"},
            "analyst_pipeline": {
                "status": "success",
                "deferred_state_merged": True,
                "extractions": [
                    {
                        "type": "attribute",
                        "entity": "Ren",
                        "attribute": "status.mood",
                        "old_value": "neutral",
                        "new_value": "annoyed",
                        "committed": True,
                    }
                ],
            },
        },
    )
    blob = "\n".join(lines)
    assert "deferred_state_merged=True" in blob

    turn_console.log_deferred_analyst_console(
        turn_no=3,
        user_input="hello",
        diagnostics={
            "analyst_pipeline": {"status": "success", "deferred_state_merged": True},
        },
        merged=True,
        outcome="complete",
    )


def test_turn_console_shows_few_shot_reprime(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    lines = turn_console.format_turn_console_lines(
        user_input="hi",
        narration="ok",
        diagnostics={
            "dpr": {"mode": "social"},
            "starting_scenario_preview": "Apartment. Toilet paper crisis.",
            "narration_few_shot": {
                "used": True,
                "reprime": True,
                "source": "generic",
                "input_preview": "Player action: The challenger enters",
                "output_preview": "The room holds its breath",
            },
        },
        result={"turn_count": 2},
    )
    blob = "\n".join(lines)
    assert "starting_scenario: Apartment. Toilet paper crisis." in blob
    assert "few-shot: used (repetition reprime) source=generic" in blob
    assert "Where's Mira?" not in blob


def test_turn_console_shows_cooldowns_after_fallback(monkeypatch):
    from engine.llm_router.cooldowns import clear_provider_cooldown, mark_provider_rate_limited

    clear_provider_cooldown()
    mark_provider_rate_limited("gemini", "503", cooldown_s=45)
    try:
        lines = turn_console.format_turn_console_lines(
            user_input="hi",
            narration="text",
            diagnostics={
                "llm_routes": [
                    {
                        "stage": "narrator",
                        "provider": "cursor_dev",
                        "model": "auto",
                        "fallback_used": True,
                        "failed": ["gemini/gemini-3.5-flash: 503"],
                    }
                ],
            },
        )
        joined = "\n".join(lines)
        assert "cooldowns:" in joined
        assert "gemini=" in joined
    finally:
        clear_provider_cooldown()


def test_turn_console_shows_fallback_skips(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    lines = turn_console.format_turn_console_lines(
        user_input="hi",
        narration="ok",
        diagnostics={
            "dpr": {"mode": "social"},
            "llm_routes": [
                {
                    "stage": "narrator",
                    "provider": "groq",
                    "model": "qwen/qwen3.6-27b",
                    "fallback_used": True,
                    "skipped": ["anthropic (not configured)", "openai (not configured)"],
                    "failed": [],
                }
            ],
        },
        result={"turn_count": 1},
    )
    blob = "\n".join(lines)
    assert "fallback chain:" in blob
    assert "anthropic (not configured)" in blob
    assert "[fallback]" in blob
