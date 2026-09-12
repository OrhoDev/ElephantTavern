"""Retired chat model ID migration."""

from __future__ import annotations

from engine.model_config import (
    DEFAULT_ROUTING,
    FallbackChain,
    ModelAssignment,
    _chain_uses_groq_utility_creative,
    normalize_chat_model_id,
)


def test_normalize_retired_groq_and_gemini_models():
    assert normalize_chat_model_id("groq", "llama-3.3-70b-versatile") == "openai/gpt-oss-20b"
    assert normalize_chat_model_id("groq", "openai/gpt-oss-120b") == "openai/gpt-oss-20b"
    assert normalize_chat_model_id("groq", "qwen/qwen3.6-27b") == "openai/gpt-oss-20b"
    assert normalize_chat_model_id("groq", "llama-3.1-8b-instant") == "openai/gpt-oss-20b"
    assert normalize_chat_model_id("gemini", "gemini-2.0-flash") == "gemini-3.5-flash"
    assert normalize_chat_model_id("gemini", "gemini-2.0-flash-lite") == "gemini-3.5-flash-lite"
    assert normalize_chat_model_id("gemini", "gemini-3.6-flash") == "gemini-3.5-flash"
    assert normalize_chat_model_id("gemini", "gemini-3.5-flash") == "gemini-3.5-flash"


def test_narrator_default_has_gemini_storytelling_not_groq_utility():
    providers = [a.provider for a in DEFAULT_ROUTING["narrator"].assignments]
    models = [a.model for a in DEFAULT_ROUTING["narrator"].assignments]
    assert "gemini" in providers
    assert "gemini-3.5-flash" in models
    assert "groq" not in providers


def test_chain_detects_groq_utility_creative():
    weak = FallbackChain([
        ModelAssignment("anthropic", "claude-sonnet-4-6", 1000, 0.8),
        ModelAssignment("groq", "openai/gpt-oss-20b", 1000, 0.8),
    ])
    assert _chain_uses_groq_utility_creative(weak) is True
    strong = DEFAULT_ROUTING["narrator"]
    assert _chain_uses_groq_utility_creative(strong) is False
