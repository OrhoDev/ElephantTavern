"""
Unified LLM router.  All pipeline stages call `ask()` with a task label;
the router resolves the correct provider + model via the routing config,
tries fallbacks on failure, and returns the same 4-tuple as individual providers:

    (content: str, prompt_tokens: int, completion_tokens: int, status: str)

A synchronous wrapper `ask_sync()` is provided for contexts that cannot be async
(e.g. analyst sub-calls inside ThreadPoolExecutor).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from engine.keys import get_key, ollama_url
from engine.model_config import ModelAssignment, get_routing_config

logger = logging.getLogger(__name__)

# Cached Ollama reachability — avoid hammering /api/tags on every sub-call.
_OLLAMA_PROBE_AT: float = 0.0
_OLLAMA_PROBE_OK: bool = False
_OLLAMA_PROBE_TTL_S = 15.0

# Responses that mean "try the next provider in the chain".
_FAILURE_PREFIXES = (
    "API Error:",
    "[All providers failed",
    "[Routing error",
)
_FAILURE_EXACT = {
    "(Local engine error.)",
    "(Local engine error)",
}


def _probe_ollama(timeout_s: float = 1.0) -> bool:
    try:
        import requests

        r = requests.get(ollama_url("/api/tags"), timeout=(0.4, timeout_s))
        return bool(r.ok)
    except Exception:
        return False


def _ollama_available() -> bool:
    global _OLLAMA_PROBE_AT, _OLLAMA_PROBE_OK
    now = time.monotonic()
    if now - _OLLAMA_PROBE_AT < _OLLAMA_PROBE_TTL_S:
        return _OLLAMA_PROBE_OK
    _OLLAMA_PROBE_OK = _probe_ollama()
    _OLLAMA_PROBE_AT = now
    return _OLLAMA_PROBE_OK


def invalidate_ollama_probe_cache() -> None:
    """Call after Ollama is started/stopped so the next turn re-probes."""
    global _OLLAMA_PROBE_AT
    _OLLAMA_PROBE_AT = 0.0


def _provider_available(provider: str, kwargs: dict) -> bool:
    """True when this provider has credentials / a reachable endpoint."""
    if provider == "groq":
        key = (kwargs.get("api_key") or "").strip() or (get_key("GROQ_API_KEY") or "")
        return bool(key)
    if provider == "anthropic":
        return bool(get_key("ANTHROPIC_API_KEY"))
    if provider == "openai":
        return bool(get_key("OPENAI_API_KEY"))
    if provider == "ollama":
        return _ollama_available()
    return False


def _is_failed_response(content: str | None) -> bool:
    if not content or not str(content).strip():
        return True
    text = str(content).strip()
    if text in _FAILURE_EXACT:
        return True
    return any(text.startswith(p) for p in _FAILURE_PREFIXES)


# ---------------------------------------------------------------------------
# Internal dispatch
# ---------------------------------------------------------------------------

def _call_provider_sync(
    assignment: ModelAssignment,
    prompt: str,
    system: str,
    **kwargs,
) -> tuple[str, int, int, str]:
    """Synchronously call the provider described by *assignment*."""
    provider = assignment.provider

    # Merge task-level defaults with caller kwargs (caller wins for temperature/max_tokens).
    call_kwargs = {
        "temperature": assignment.temperature,
        "max_tokens": assignment.max_tokens,
        "model": assignment.model,
        **kwargs,
    }

    if provider == "groq":
        from engine.engine_groq import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider == "ollama":
        from engine.engine_local import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider == "anthropic":
        from engine.engine_anthropic import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider == "openai":
        from engine.engine_openai import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    raise ValueError(f"Unknown provider: {provider!r}")


# ---------------------------------------------------------------------------
# Public sync entry point
# ---------------------------------------------------------------------------

def ask_sync(
    task: str,
    prompt: str,
    system: str = "",
    routing_config: Optional[dict] = None,
    **kwargs,
) -> tuple[str, int, int, str]:
    """
    Synchronous version of ask().  Safe to call from threads / ThreadPoolExecutor.

    Returns (content, prompt_tokens, completion_tokens, status).
    Never raises — returns an error tuple on total failure.
    """
    if routing_config is None:
        routing_config = get_routing_config()

    chain = routing_config.get(task)
    if not chain:
        logger.error(f"[llm_router] No config for task '{task}'")
        return f"[Routing error: unknown task '{task}']", 0, 0, ""

    last_error: Optional[Exception] = None
    skipped: list[str] = []

    for i, assignment in enumerate(chain.assignments):
        if not _provider_available(assignment.provider, kwargs):
            skipped.append(f"{assignment.provider} (not configured)")
            continue

        try:
            content, p, c, status = _call_provider_sync(assignment, prompt, system, **kwargs)
            if _is_failed_response(content):
                raise RuntimeError(
                    (content or "(empty response)")[:240],
                )
            if skipped:
                logger.info(
                    f"[llm_router] task='{task}' using {assignment.provider}/{assignment.model} "
                    f"(skipped: {', '.join(skipped)})"
                )
            try:
                from engine.llm_debug import record_llm_response

                record_llm_response(task, content, p, c, status)
            except Exception:
                pass
            return content, p, c, status
        except Exception as e:
            last_error = e
            has_more = any(
                _provider_available(a.provider, kwargs)
                for a in chain.assignments[i + 1 :]
            )
            short = f"{assignment.provider}/{assignment.model}: {type(e).__name__}"
            if has_more:
                logger.debug("[llm_router] task=%r %s (trying next)", task, short)
            else:
                logger.warning("[llm_router] task=%r %s", task, short)

    if skipped:
        logger.error(
            f"[llm_router] task='{task}' exhausted fallbacks. "
            f"Skipped (no key/endpoint): {', '.join(skipped)}. Last: {last_error}"
        )
    else:
        logger.error(f"[llm_router] task='{task}' exhausted all fallbacks. Last: {last_error}")
    fail_msg = f"[All providers failed for task '{task}']"
    try:
        from engine.llm_debug import record_llm_response

        record_llm_response(task, fail_msg, 0, 0, "failed")
    except Exception:
        pass
    return fail_msg, 0, 0, ""


async def ask(
    task: str,
    prompt: str,
    system: str = "",
    routing_config: Optional[dict] = None,
    **kwargs,
) -> tuple[str, int, int, str]:
    """
    Async version — wraps ask_sync in asyncio.to_thread so it doesn't block
    the event loop.  Returns (content, prompt_tokens, completion_tokens, status).
    """
    return await asyncio.to_thread(ask_sync, task, prompt, system, routing_config, **kwargs)

async def _call_provider_stream(assignment, prompt, system, **kwargs):
    provider = assignment.provider
    call_kwargs = {
        "temperature": assignment.temperature,
        "max_tokens": assignment.max_tokens,
        "model": assignment.model,
        **kwargs,
    }
    if provider == "groq":
        from engine.engine_groq import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "ollama":
        from engine.engine_local import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "anthropic":
        from engine.engine_anthropic import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    
    # Fallback to sync wrapper
    async def _fallback_stream():
        yield f"API Error: stream not supported for provider '{provider}'"
    return _fallback_stream()

async def ask_stream(
    task: str,
    prompt: str,
    system: str = "",
    routing_config: Optional[dict] = None,
    **kwargs,
):
    if routing_config is None:
        routing_config = get_routing_config()

    chain = routing_config.get(task)
    if not chain:
        logger.error(f"[llm_router] No config for task '{task}'")
        yield f"[Routing error: unknown task '{task}']"
        return

    last_error: Optional[Exception] = None
    skipped: list[str] = []

    for i, assignment in enumerate(chain.assignments):
        if not _provider_available(assignment.provider, kwargs):
            skipped.append(f"{assignment.provider} (not configured)")
            continue

        try:
            stream = await _call_provider_stream(assignment, prompt, system, **kwargs)
            async for chunk in stream:
                yield chunk
            return
        except Exception as e:
            last_error = e
            has_more = any(
                _provider_available(a.provider, kwargs)
                for a in chain.assignments[i + 1 :]
            )
            short = f"{assignment.provider}/{assignment.model} (stream): {type(e).__name__}"
            if has_more:
                logger.debug("[llm_router] task=%r %s (trying next)", task, short)
            else:
                logger.warning("[llm_router] task=%r %s", task, short)

    yield f"[All providers failed for task '{task}']"
