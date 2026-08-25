"""LLM debug log helper."""

import os
from pathlib import Path

from engine import llm_debug


def test_record_llm_response_writes_file(tmp_path, monkeypatch):
    log_file = tmp_path / "llm_responses.log"
    monkeypatch.setattr(llm_debug, "_LOG_DIR", tmp_path)
    monkeypatch.setattr(llm_debug, "_LOG_FILE", log_file)
    monkeypatch.setenv("LLM_DEBUG_QUIET", "1")

    llm_debug.begin_turn_log()
    llm_debug.record_llm_response(
        "intent", '{"a":1}', 10, 5, "ok", provider="gemini", model="gemini-2.5-flash"
    )
    llm_debug.record_stage_skip("referee", "no_rules")
    entries = llm_debug.end_turn_log()

    assert len(entries) == 2
    assert entries[0]["stage"] == "intent"
    assert entries[0]["content"] == '{"a":1}'
    assert entries[0]["provider"] == "gemini"
    assert entries[0]["model"] == "gemini-2.5-flash"
    assert entries[1]["skipped"] is True
    text = log_file.read_text(encoding="utf-8")
    assert "stage=intent" in text
    assert "route=gemini/gemini-2.5-flash" in text
    assert "SKIPPED: no_rules" in text


def test_summarize_llm_routes_omits_skips_and_keeps_fallback():
    summary = llm_debug.summarize_llm_routes(
        [
            {"stage": "referee", "skipped": True, "reason": "social"},
            {
                "stage": "narrator",
                "skipped": False,
                "provider": "groq",
                "model": "llama-3.3-70b-versatile",
                "status": "ok",
                "fallback_used": True,
                "skipped_providers": ["anthropic"],
                "failed": ["openai"],
            },
        ]
    )
    assert len(summary) == 1
    assert summary[0]["stage"] == "narrator"
    assert summary[0]["provider"] == "groq"
    assert summary[0]["fallback_used"] is True
    assert summary[0]["skipped"] == ["anthropic"]
    assert summary[0]["failed"] == ["openai"]

