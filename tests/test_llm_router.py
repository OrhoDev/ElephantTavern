"""LLM router — skip unconfigured providers and treat local/API failures as fallback."""

from unittest.mock import MagicMock, patch

import pytest

from engine.llm_router import (
    _is_failed_response,
    _provider_available,
    ask_sync,
    invalidate_ollama_probe_cache,
)
from engine.model_config import FallbackChain, ModelAssignment


def test_is_failed_response_detects_local_and_api_errors():
    assert _is_failed_response("API Error: No GROQ_API_KEY configured.")
    assert _is_failed_response("(Local engine error.)")
    assert _is_failed_response("")
    assert _is_failed_response("   ")
    assert not _is_failed_response("The alley is quiet.")


def test_provider_available_groq_only():
    with patch("engine.llm_router.get_key") as gk, patch(
        "engine.llm_router._ollama_available", return_value=False
    ):
        gk.side_effect = lambda name: "gsk_test" if name == "GROQ_API_KEY" else None
        assert _provider_available("groq", {})
        assert not _provider_available("anthropic", {})
        assert not _provider_available("openai", {})
        assert not _provider_available("ollama", {})


def test_provider_available_groq_session_override():
    with patch("engine.llm_router.get_key", return_value=None), patch(
        "engine.llm_router._ollama_available", return_value=False
    ):
        assert _provider_available("groq", {"api_key": "gsk_session"})


def test_ask_sync_skips_ollama_when_down_uses_groq():
    invalidate_ollama_probe_cache()
    chain = {
        "intent": FallbackChain(
            [
                ModelAssignment("ollama", "llama3.1:8b", max_tokens=100, temperature=0.0),
                ModelAssignment("groq", "llama-3.1-8b-instant", max_tokens=100, temperature=0.0),
            ]
        )
    }

    with patch("engine.llm_router._ollama_available", return_value=False), patch(
        "engine.llm_router._call_provider_sync",
        return_value=("NPCs wait.", 10, 5, ""),
    ) as call:
        content, p, c, status = ask_sync(
            "intent", "hello", routing_config=chain, api_key="gsk_test"
        )

    assert content == "NPCs wait."
    call.assert_called_once()
    assert call.call_args[0][0].provider == "groq"


def test_ask_sync_falls_through_local_error_to_groq():
    chain = {
        "referee": FallbackChain(
            [
                ModelAssignment("ollama", "llama3.2:3b", max_tokens=50, temperature=0.0),
                ModelAssignment("groq", "llama-3.1-8b-instant", max_tokens=50, temperature=0.0),
            ]
        )
    }

    def fake_call(assignment, prompt, system, **kw):
        if assignment.provider == "ollama":
            return "(Local engine error.)", 0, 0, ""
        return "VALID", 1, 1, ""

    with patch("engine.llm_router._ollama_available", return_value=True), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ):
        content, _, _, _ = ask_sync("referee", "x", routing_config=chain, api_key="gsk_test")

    assert content == "VALID"
