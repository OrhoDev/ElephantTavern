"""Retired chat model ID migration."""

from __future__ import annotations

from engine.model_config import normalize_chat_model_id


def test_normalize_retired_groq_and_gemini_models():
    assert normalize_chat_model_id("groq", "llama-3.3-70b-versatile") == "openai/gpt-oss-120b"
    assert normalize_chat_model_id("groq", "llama-3.1-8b-instant") == "openai/gpt-oss-20b"
    assert normalize_chat_model_id("gemini", "gemini-2.0-flash") == "gemini-3.5-flash"
    assert normalize_chat_model_id("gemini", "gemini-2.0-flash-lite") == "gemini-3.5-flash-lite"
    assert normalize_chat_model_id("gemini", "gemini-3.6-flash") == "gemini-3.5-flash"
    assert normalize_chat_model_id("gemini", "gemini-3.5-flash") == "gemini-3.5-flash"
    assert normalize_chat_model_id("groq", "openai/gpt-oss-120b") == "openai/gpt-oss-120b"
