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
        narration='Kim nodded. [[D1:Kim]]',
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
            "analyst_skip": {"skipped": True, "reason": "no_material_change"},
            "analyst_material": {"hit": False, "reason": "stable_turn"},
            "analyst_pipeline": {"skipped": True},
        },
        result={"turn_count": 4, "narration_text": "Kim nodded."},
    )
    blob = "\n".join(lines)
    assert "TURN #4" in blob
    assert "mode=social" in blob
    assert "100P/40C" in blob
    assert "narrator=anthropic/claude-sonnet-4-5" in blob
    assert "Kim nodded" in blob
    assert "hits=1" in blob
    assert "no_material_change" in blob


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
    assert "Where's Scott?" not in blob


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
