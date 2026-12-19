"""LLM router - skip unconfigured providers and treat local/API failures as fallback."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from engine.llm_router import (
    _is_failed_response,
    _provider_available,
    _split_stream_chunk,
    ask_stream,
    ask_sync,
    invalidate_ollama_probe_cache,
)
from engine.model_config import FallbackChain, ModelAssignment


def test_is_failed_response_detects_local_and_api_errors():
    assert _is_failed_response("API Error: No GROQ_API_KEY configured.")
    assert _is_failed_response("[Stream Error: 429 RESOURCE_EXHAUSTED]")
    assert _is_failed_response("ERROR: Rate Limit. Resets in 46.83s.")
    assert _is_failed_response("(Local engine error.)")
    assert _is_failed_response("")
    assert _is_failed_response("   ")
    assert not _is_failed_response("The alley is quiet.")


def test_split_stream_chunk_strips_error_suffix():
    safe, err = _split_stream_chunk('Ren steps forward.\n[Stream Error: 429]')
    assert safe == "Ren steps forward."
    assert err == "[Stream Error: 429]"


def test_ask_stream_silent_fallback_on_provider_error_chunk():
    from engine.llm_router.cooldowns import clear_provider_cooldown
    from engine.model_config import FallbackChain, ModelAssignment

    clear_provider_cooldown()

    chain = {
        "narrator": FallbackChain(
            [
                ModelAssignment("gemini", "gemini-2.0-flash", max_tokens=100, temperature=0.7),
                ModelAssignment("groq", "llama-3.3-70b-versatile", max_tokens=100, temperature=0.7),
            ]
        )
    }

    async def gemini_fail():
        yield "\n[Stream Error: 429 RESOURCE_EXHAUSTED]"

    async def groq_ok():
        yield 'Lane: "This isn\'t over."'

    diagnostics: dict = {}

    async def fake_call(assignment, prompt, system, **kw):
        if assignment.provider == "gemini":
            return gemini_fail()
        return groq_ok()

    async def _run():
        with patch("engine.llm_router._provider_available", return_value=True), patch(
            "engine.llm_router._call_provider_stream", side_effect=fake_call
        ):
            chunks = []
            async for piece in ask_stream(
                "narrator",
                "prompt",
                routing_config=chain,
                diagnostics=diagnostics,
            ):
                chunks.append(piece)
        return chunks

    chunks = asyncio.run(_run())
    assert chunks == ['Lane: "This isn\'t over."']
    assert not any("[Stream Error" in c for c in chunks)
    assert len(diagnostics.get("stream_fallback_applied") or []) == 1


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


def test_async_ask_publishes_last_route_to_caller():
    from engine.llm_router import _set_last_llm_route, ask, get_last_llm_route

    _set_last_llm_route("cohere", "command-a", task="world_event", skipped=["gemini"])

    chain = {
        "narrator": FallbackChain(
            [
                ModelAssignment("groq", "llama-3.1-8b-instant", max_tokens=50, temperature=0.0),
            ]
        )
    }

    def fake_call(assignment, prompt, system, **kw):
        return "The gate is quiet.", 1, 1, ""

    async def _run():
        with patch("engine.llm_router._call_provider_sync", side_effect=fake_call):
            content, _, _, _ = await ask(
                "narrator", "x", routing_config=chain, api_key="gsk_test"
            )
        return content, get_last_llm_route()

    content, route = asyncio.run(_run())
    assert content == "The gate is quiet."
    assert route is not None
    assert route["provider"] == "groq"
    assert route["task"] == "narrator"
    assert route["fallback_used"] is False


def test_ask_sync_records_fallback_on_last_route():
    from engine.llm_router import get_last_llm_route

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
    route = get_last_llm_route()
    assert route is not None
    assert route["provider"] == "groq"
    assert route["fallback_used"] is True
    assert any("ollama" in item for item in (route.get("failed") or []))
    from engine.llm_router.cooldowns import clear_provider_cooldown, mark_provider_rate_limited

    clear_provider_cooldown()
    mark_provider_rate_limited("gemini", "429 RESOURCE_EXHAUSTED", cooldown_s=120)

    chain = {
        "narrator": FallbackChain(
            [
                ModelAssignment("gemini", "gemini-2.0-flash", max_tokens=100, temperature=0.7),
                ModelAssignment("groq", "llama-3.3-70b-versatile", max_tokens=100, temperature=0.7),
            ]
        )
    }

    with patch("engine.llm_router._call_provider_sync", return_value=("OK narration.", 5, 5, "")) as call:
        content, _, _, _ = ask_sync("narrator", "prompt", routing_config=chain, api_key="gsk_test")

    assert content == "OK narration."
    call.assert_called_once()
    assert call.call_args[0][0].provider == "groq"
    clear_provider_cooldown()


def test_rate_limit_response_triggers_cooldown_and_fallback():
    from engine.llm_router.cooldowns import active_cooldowns, clear_provider_cooldown, provider_in_cooldown

    clear_provider_cooldown()
    chain = {
        "intent": FallbackChain(
            [
                ModelAssignment("groq", "llama-3.1-8b-instant", max_tokens=100, temperature=0.0),
                ModelAssignment("gemini", "gemini-2.0-flash", max_tokens=100, temperature=0.0),
            ]
        )
    }

    def fake_call(assignment, prompt, system, **kw):
        if assignment.provider == "groq":
            return "ERROR: Rate Limit. Resets in 30s.", 0, 0, ""
        return "NPC plan.", 1, 1, ""

    with patch("engine.llm_router._call_provider_sync", side_effect=fake_call):
        content, _, _, _ = ask_sync("intent", "x", routing_config=chain)
    assert content == "NPC plan."
    assert provider_in_cooldown("groq")
    assert "groq" in active_cooldowns()
    clear_provider_cooldown()


def test_gemini_503_triggers_capacity_cooldown():
    from engine.llm_router.cooldowns import (
        clear_provider_cooldown,
        is_transient_capacity_error,
        note_provider_failure,
        provider_in_cooldown,
    )

    clear_provider_cooldown()
    blob = (
        "API Error: 503 UNAVAILABLE. {'error': {'code': 503, "
        "'message': 'This model is currently experiencing high demand.', 'status': 'UNAVAILABLE'}}"
    )
    assert is_transient_capacity_error(blob)
    secs = note_provider_failure("gemini", blob)
    assert secs is not None and secs >= 30
    assert provider_in_cooldown("gemini")
    clear_provider_cooldown()


def test_gemini_quota_exhausted_uses_long_cooldown():
    from engine.llm_router.cooldowns import (
        clear_provider_cooldown,
        cooldown_remaining_s,
        note_provider_failure,
    )

    clear_provider_cooldown()
    blob = (
        "[Stream Error: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, "
        "'message': 'You exceeded your current quota, please check your plan'}}]"
    )
    assert note_provider_failure("gemini", blob) >= 200
    assert cooldown_remaining_s("gemini") > 200
    clear_provider_cooldown()


def test_gemini_penalty_rejection_cools_the_provider():
    from engine.llm_router.cooldowns import (
        clear_provider_cooldown,
        is_hard_client_schema_error,
        note_provider_failure,
        provider_in_cooldown,
    )

    clear_provider_cooldown()
    blob = (
        "[Stream Error: 400 INVALID_ARGUMENT. {'error': {'code': 400, "
        "'message': 'Penalty is not enabled for this model'}}]"
    )
    assert is_hard_client_schema_error(blob)
    assert note_provider_failure("gemini", blob) is not None
    assert provider_in_cooldown("gemini")
    clear_provider_cooldown()


def test_groq_schema_error_triggers_client_schema_cooldown():
    from engine.llm_router.cooldowns import (
        clear_provider_cooldown,
        is_hard_client_schema_error,
        note_provider_failure,
        provider_in_cooldown,
    )

    clear_provider_cooldown()
    blob = (
        "invalid JSON schema for response_format: 'narration_spliced': "
        "/properties/dialogue/items/properties/text/pattern: "
        "pattern uses unsupported regex features (lookarounds/backrefs)"
    )
    assert is_hard_client_schema_error(blob)
    secs = note_provider_failure("groq", blob)
    assert secs is not None and secs >= 60
    assert provider_in_cooldown("groq")
    clear_provider_cooldown()


def test_cooled_down_provider_skip_reason_includes_remaining():
    from engine.llm_router.cooldowns import clear_provider_cooldown, mark_provider_rate_limited
    from engine.llm_router import _provider_skip_reason

    clear_provider_cooldown()
    mark_provider_rate_limited("mistral", "rate limit", cooldown_s=90)
    reason = _provider_skip_reason("mistral", {})
    assert reason is not None
    assert "rate limited" in reason
    assert "s" in reason
    clear_provider_cooldown()


def test_invalid_api_key_marks_provider_cooldown():
    from engine.llm_router.cooldowns import (
        clear_provider_cooldown,
        cooldown_remaining_s,
        note_provider_failure,
        provider_in_cooldown,
    )

    clear_provider_cooldown()
    blob = (
        "API Error: {'error': {'message': 'Incorrect API key provided: b2b104*****d97e.', "
        "'type': 'authentication_error', 'code': 'invalid_api_key'}}"
    )
    assert note_provider_failure("sambanova", blob) is not None
    assert provider_in_cooldown("sambanova")
    assert cooldown_remaining_s("sambanova") > 300
    from engine.llm_router.cooldowns import cooldown_skip_reason

    assert cooldown_skip_reason("sambanova") == "invalid key"
    clear_provider_cooldown()


def test_expired_cooldown_drops_skip_kind():
    from engine.llm_router import cooldowns

    cooldowns.clear_provider_cooldown()
    cooldowns.note_provider_failure(
        "sambanova",
        "API Error: 401 invalid_api_key Incorrect API key",
    )
    cooldowns._COOLDOWN_UNTIL["sambanova"] = 0.0
    assert cooldowns.provider_in_cooldown("sambanova") is False
    assert "sambanova" not in cooldowns._COOLDOWN_KIND
    cooldowns.clear_provider_cooldown()


def test_payment_required_402_triggers_cooldown_and_fallback():
    from engine.llm_router.cooldowns import (
        active_cooldowns,
        clear_provider_cooldown,
        cooldown_remaining_s,
        is_rate_limit_error,
        provider_in_cooldown,
    )

    clear_provider_cooldown()
    blob = (
        "API Error: Error code: 402 - {'message': 'Payment required to access this resource. "
        "Visit your billing tab.', 'type': 'payment_required_error', 'param': 'quota', "
        "'code': 'payment_required'}"
    )
    assert is_rate_limit_error(blob)
    chain = {
        "referee": FallbackChain(
            [
                ModelAssignment("cerebras", "gpt-oss-120b", max_tokens=100, temperature=0.0),
                ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=100, temperature=0.0),
            ]
        )
    }

    calls = []

    def fake_call(assignment, prompt, system, **kw):
        calls.append(assignment.provider)
        if assignment.provider == "cerebras":
            return blob, 0, 0, ""
        return "VALID", 1, 1, ""

    with patch("engine.llm_router._provider_configured", return_value=True), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ):
        content, _, _, _ = ask_sync("referee", "x", routing_config=chain)
        content2, _, _, _ = ask_sync("referee", "x", routing_config=chain)

    assert content == "VALID"
    assert content2 == "VALID"
    assert calls == ["cerebras", "groq", "groq"]
    assert provider_in_cooldown("cerebras")
    assert cooldown_remaining_s("cerebras") > 300
    assert "cerebras" in active_cooldowns()
    clear_provider_cooldown()


def test_ask_sync_retries_transient_connection_error_once():
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown()
    chain = {
        "narrator": FallbackChain(
            [
                ModelAssignment("deepseek", "deepseek-flash", max_tokens=100, temperature=0.7),
                ModelAssignment("cohere", "command-a", max_tokens=100, temperature=0.7),
            ]
        )
    }
    calls = []

    def fake_call(assignment, prompt, system, **kw):
        calls.append(assignment.provider)
        if assignment.provider == "deepseek" and calls.count("deepseek") == 1:
            return "API Error: Connection error.", 0, 0, ""
        return "The market is quiet.", 4, 3, ""

    with patch("engine.llm_router._provider_available", return_value=True), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ), patch("engine.llm_router.time.sleep"):
        content, _, _, _ = ask_sync("narrator", "prompt", routing_config=chain)

    assert content == "The market is quiet."
    assert calls == ["deepseek", "deepseek"]
    clear_provider_cooldown()


def test_ask_stream_retries_transient_connection_error_once():
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown()
    chain = {
        "narrator": FallbackChain(
            [
                ModelAssignment("deepseek", "deepseek-flash", max_tokens=100, temperature=0.7),
                ModelAssignment("cohere", "command-a", max_tokens=100, temperature=0.7),
            ]
        )
    }
    calls = []

    async def deepseek_fail():
        yield "API Error: Connection error."

    async def deepseek_ok():
        yield "The market is quiet."

    async def fake_call(assignment, prompt, system, **kw):
        calls.append(assignment.provider)
        if assignment.provider == "deepseek" and calls.count("deepseek") == 1:
            return deepseek_fail()
        return deepseek_ok()

    async def _run():
        with patch("engine.llm_router._provider_available", return_value=True), patch(
            "engine.llm_router._call_provider_stream", side_effect=fake_call
        ), patch("engine.llm_router.asyncio.sleep", new_callable=AsyncMock):
            chunks = []
            async for piece in ask_stream("narrator", "prompt", routing_config=chain):
                chunks.append(piece)
            return chunks

    chunks = asyncio.run(_run())
    assert chunks == ["The market is quiet."]
    assert calls == ["deepseek", "deepseek"]
    clear_provider_cooldown()


def test_ask_sync_exhausted_includes_exact_provider_errors():
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown()
    chain = {
        "narrator": FallbackChain(
            [
                ModelAssignment("gemini", "gemini-3.1-flash-lite-preview", max_tokens=100, temperature=0.7),
                ModelAssignment("cerebras", "gpt-oss-120b", max_tokens=100, temperature=0.7),
            ]
        )
    }

    def fake_call(assignment, prompt, system, **kw):
        if assignment.provider == "gemini":
            return "API Error: 429 RESOURCE_EXHAUSTED You exceeded your current quota.", 0, 0, ""
        return "API Error: Error code: 402 - Payment required to access this resource.", 0, 0, ""

    with patch("engine.llm_router._provider_available", return_value=True), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ):
        content, _, _, _ = ask_sync("narrator", "prompt", routing_config=chain)

    assert content.startswith("[All providers failed for task 'narrator']")
    assert "RESOURCE_EXHAUSTED" in content
    assert "402" in content or "Payment required" in content
    assert "gemini" in content.lower()
    assert "cursor" not in content.lower()
    clear_provider_cooldown()


def test_ask_sync_does_not_call_cursor_when_chain_fails():
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown()
    chain = {
        "narrator": FallbackChain(
            [ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=100, temperature=0.7)]
        )
    }

    def fake_call(assignment, prompt, system, **kw):
        return "API Error: 429 RESOURCE_EXHAUSTED", 0, 0, ""

    with patch("engine.llm_router._provider_available", return_value=True), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ), patch("engine.dev_cursor_llm.cursor_dev_primary", return_value=True), patch(
        "engine.dev_cursor_llm.cursor_dev_ask",
        return_value=("Cursor must not run", 1, 1, "cursor_dev_ok"),
    ) as cursor_ask:
        content, _, _, _ = ask_sync("narrator", "prompt", routing_config=chain)

    cursor_ask.assert_not_called()
    assert content.startswith("[All providers failed for task 'narrator']")
    clear_provider_cooldown()


def test_ask_stream_does_not_call_cursor_when_chain_fails():
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown()
    chain = {
        "narrator": FallbackChain(
            [ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=100, temperature=0.7)]
        )
    }

    async def gemini_fail():
        yield "\n[Stream Error: 429 RESOURCE_EXHAUSTED]"

    async def fake_call(assignment, prompt, system, **kw):
        return gemini_fail()

    async def _run():
        with patch("engine.llm_router._provider_available", return_value=True), patch(
            "engine.llm_router._call_provider_stream", side_effect=fake_call
        ), patch("engine.dev_cursor_llm.cursor_dev_primary", return_value=True), patch(
            "engine.dev_cursor_llm.cursor_dev_ask",
            return_value=("Cursor must not run", 1, 1, "cursor_dev_ok"),
        ) as cursor_ask:
            chunks = []
            async for piece in ask_stream("narrator", "prompt", routing_config=chain):
                chunks.append(piece)
        return chunks, cursor_ask

    chunks, cursor_ask = asyncio.run(_run())
    cursor_ask.assert_not_called()
    text = "".join(chunks)
    assert text.startswith("[All providers failed for task 'narrator']")
    assert "Cursor must not run" not in text
    clear_provider_cooldown()


def test_subscription_402_is_a_billing_lockout():
    from engine.llm_router.cooldowns import (
        clear_provider_cooldown,
        cooldown_skip_reason,
        note_provider_failure,
    )

    clear_provider_cooldown()
    blob = (
        "API Error: You need a subscription to access this API. "
        "billing_no_api_budget_configured"
    )
    secs = note_provider_failure("mistral", blob)
    assert secs is not None and secs > 300
    assert cooldown_skip_reason("mistral") == "billing"
    clear_provider_cooldown()


def test_account_lockout_survives_memory_reset_until_the_key_changes(monkeypatch, tmp_path):
    from engine.llm_router import cooldowns

    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))

    def fake_key(name):
        return "old-key" if name == "SAMBANOVA_API_KEY" else None

    monkeypatch.setattr("engine.keys.get_key", fake_key)
    cooldowns.clear_provider_cooldown()
    cooldowns.note_provider_failure(
        "sambanova",
        "API Error: 401 invalid_api_key Incorrect API key",
    )
    cooldowns._COOLDOWN_UNTIL["sambanova"] = 0.0
    assert cooldowns.provider_in_cooldown("sambanova") is False
    assert cooldowns.cooldown_skip_reason("sambanova") == "invalid key"

    monkeypatch.setattr(
        "engine.keys.get_key",
        lambda name: "new-key" if name == "SAMBANOVA_API_KEY" else None,
    )
    assert cooldowns.cooldown_skip_reason("sambanova") is None
    cooldowns.clear_provider_cooldown()


def test_set_key_clears_that_provider_cooldown(monkeypatch, tmp_path):
    import os

    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    previous = os.environ.get("SAMBANOVA_API_KEY")
    cleared = []
    monkeypatch.setattr(
        "engine.llm_router.cooldowns.clear_provider_cooldown",
        lambda provider="": cleared.append(provider),
    )
    from engine.keys import clear_key, set_key

    try:
        set_key("SAMBANOVA_API_KEY", "replacement-key")
        assert cleared == ["sambanova"]
        clear_key("SAMBANOVA_API_KEY")
        assert cleared[-1] == "sambanova"
    finally:
        if previous is None:
            os.environ.pop("SAMBANOVA_API_KEY", None)
        else:
            os.environ["SAMBANOVA_API_KEY"] = previous


def test_uncapped_analyst_requests_a_full_extraction():
    from engine.llm_router import ANALYST_COMPLETION_WHEN_UNCAPPED, ask_sync

    chain = {
        "analyst": FallbackChain(
            [ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=0, temperature=0.1)]
        )
    }

    with patch(
        "engine.llm_router._call_provider_sync",
        return_value=('{"changes": []}', 10, 20, ""),
    ) as call:
        ask_sync("analyst", "extract", routing_config=chain, api_key="gsk_test")

    assert call.call_args.kwargs["max_tokens"] == ANALYST_COMPLETION_WHEN_UNCAPPED


def test_analyst_non_json_hops_to_the_next_model():
    from engine.llm_router import ask_sync, get_last_llm_route

    chain = {
        "analyst": FallbackChain(
            [
                ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=0, temperature=0.1),
                ModelAssignment("groq", "llama-3.1-8b-instant", max_tokens=0, temperature=0.1),
            ]
        )
    }

    def fake_call(assignment, prompt, system, **kw):
        if assignment.model.endswith("20b"):
            return "The clerk counted the chits and said nothing useful.", 40, 16385, ""
        return '{"changes": []}', 12, 8, ""

    with patch("engine.llm_router._call_provider_sync", side_effect=fake_call):
        content, _, _, _ = ask_sync(
            "analyst", "extract", routing_config=chain, api_key="gsk_test"
        )

    assert content == '{"changes": []}'
    route = get_last_llm_route()
    assert route is not None
    assert route["model"] == "llama-3.1-8b-instant"
    assert route["fallback_used"] is True


def test_explicit_analyst_cap_is_kept():
    from engine.llm_router import ask_sync

    chain = {
        "analyst": FallbackChain(
            [ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=512, temperature=0.1)]
        )
    }

    with patch(
        "engine.llm_router._call_provider_sync",
        return_value=('{"changes": []}', 10, 20, ""),
    ) as call:
        ask_sync("analyst", "extract", routing_config=chain, api_key="gsk_test")

    assert call.call_args.kwargs.get("max_tokens") is None


def test_zero_max_tokens_is_not_sent_to_the_provider():
    from engine.llm_router import _provider_call_kwargs
    from engine.providers.groq import _completion_cap

    assignment = ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=0, temperature=0.2)
    assert "max_tokens" not in _provider_call_kwargs(assignment, {})
    assert _provider_call_kwargs(assignment, {"max_tokens": 0}).get("max_tokens") is None
    assert _provider_call_kwargs(assignment, {"max_tokens": 128})["max_tokens"] == 128
    assert _completion_cap(None) == 1024
    assert _completion_cap(0) == 1024
    assert _completion_cap(64) == 64


def test_key_status_names_a_refused_provider(monkeypatch, tmp_path):
    from engine.keys import get_all_key_status
    from engine.llm_router.cooldowns import clear_provider_cooldown, note_provider_failure

    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "engine.keys.get_key",
        lambda name: "sk-test-value" if name == "MISTRAL_API_KEY" else None,
    )
    clear_provider_cooldown()
    note_provider_failure(
        "mistral",
        "API Error: 402 You need a subscription billing_no_api_budget",
    )
    row = get_all_key_status()["MISTRAL_API_KEY"]
    assert row["skip"] == "billing"
    assert row["skip_label"] == "No subscription"
    assert "sk-test-value" not in str(row["preview"])
    clear_provider_cooldown()


def test_openai_stream_yields_deltas_and_forwards_schema():
    from types import SimpleNamespace

    from engine.llm_router import _call_provider_stream, get_last_stream_usage

    assignment = ModelAssignment(
        provider="openai",
        model="gpt-4o-mini",
        temperature=0.2,
        max_tokens=64,
    )

    def _delta(text):
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))], usage=None)

    chunks_in = [
        _delta("Hello "),
        _delta("from OpenAI"),
        SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=7, completion_tokens=3)),
    ]
    captured: dict = {}

    async def _fake_stream():
        for c in chunks_in:
            yield c

    async def _fake_create(**params):
        captured.update(params)
        return _fake_stream()

    fake_client = MagicMock()
    fake_client.chat.completions.create = _fake_create
    schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}

    async def _run():
        with patch("engine.engine_openai.get_key", return_value="sk-test"), \
                patch("openai.AsyncOpenAI", return_value=fake_client):
            stream = await _call_provider_stream(
                assignment, "hi", "sys", json_schema=schema, json_schema_name="t"
            )
            out = [c async for c in stream]
            return out, get_last_stream_usage()

    chunks, usage = asyncio.run(_run())
    assert chunks == ["Hello ", "from OpenAI"]
    assert usage == (7, 3)
    assert captured["stream"] is True
    assert captured["stream_options"] == {"include_usage": True}
    assert captured["response_format"]["type"] == "json_schema"
