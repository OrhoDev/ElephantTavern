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
import json
import logging
import os
import re
import time
from contextvars import ContextVar
from typing import Any, Callable, Optional

from engine.keys import get_key, ollama_url
from engine.llm_router.thoughts import ThoughtFilter, without_thoughts
from engine.llm_router.cooldowns import (
    is_local_provider,
    active_cooldowns,
    is_rate_limit_error,
    note_provider_failure,
)
from engine.model_config import ModelAssignment, get_routing_config
from engine.openai_compat_config import OPENAI_COMPAT_PROVIDERS

logger = logging.getLogger(__name__)

_last_reasoning: ContextVar[str] = ContextVar("last_llm_reasoning", default="")
_last_llm_route: ContextVar[Optional[dict[str, Any]]] = ContextVar(
    "last_llm_route", default=None
)
_last_stream_usage: ContextVar[Optional[tuple]] = ContextVar(
    "last_stream_usage", default=None
)
# Optional async callable(dict) for live NDJSON status during long failover waits.
_stream_status_emit: ContextVar[Optional[Callable[..., Any]]] = ContextVar(
    "stream_status_emit", default=None
)


def set_stream_status_emit(emit: Optional[Callable[..., Any]]) -> None:
    _stream_status_emit.set(emit)


async def _emit_stream_status(**payload: Any) -> None:
    emit = _stream_status_emit.get()
    if emit is None:
        return
    try:
        result = emit(payload)
        if hasattr(result, "__await__"):
            await result  # type: ignore[misc]
    except Exception:
        pass


def _resolved_model(assignment: ModelAssignment, kwargs: dict) -> str:
    override = str(kwargs.get("model") or "").strip()
    return override or assignment.model


def get_last_reasoning() -> str:
    """Scratchpad from the latest routed completion in this context. Empty if none."""
    return str(_last_reasoning.get() or "")


def _capture_provider_reasoning() -> None:
    try:
        from engine.providers.openai_compat import take_reasoning

        _last_reasoning.set(take_reasoning())
    except Exception:
        _last_reasoning.set("")


def get_last_llm_route() -> Optional[dict[str, Any]]:
    """Provider/model used by the most recent successful routed LLM call in this context."""
    route = _last_llm_route.get()
    return dict(route) if route else None


def _set_last_llm_route(
    provider: str,
    model: str,
    *,
    task: str = "",
    skipped: Optional[list[str]] = None,
    failed: Optional[list[str]] = None,
    structured_output: str = "",
    schema_dropped: bool = False,
) -> None:
    skipped_l = list(skipped or [])
    failed_l = list(failed or [])
    _last_llm_route.set({
        "task": task,
        "provider": provider,
        "model": model,
        "skipped": skipped_l,
        "failed": failed_l,
        "fallback_used": bool(skipped_l or failed_l),
        "structured_output": str(structured_output or "").strip(),
        "schema_dropped": bool(schema_dropped),
    })


def set_last_stream_usage(
    prompt_tokens: int,
    completion_tokens: int,
    cache: Optional[dict] = None,
) -> None:
    """Providers set this after a streamed completion (usage may arrive on the final chunk)."""
    _last_stream_usage.set(
        (
            max(0, int(prompt_tokens or 0)),
            max(0, int(completion_tokens or 0)),
            dict(cache or {}),
        )
    )


def get_last_stream_usage() -> tuple[int, int]:
    usage = _last_stream_usage.get()
    if usage:
        return int(usage[0]), int(usage[1])
    return 0, 0


def get_last_stream_cache() -> dict:
    usage = _last_stream_usage.get()
    if usage and len(usage) > 2 and isinstance(usage[2], dict):
        return dict(usage[2])
    return {}


def clear_last_stream_usage() -> None:
    _last_stream_usage.set(None)


def estimate_token_count(text: str) -> int:
    """Rough token estimate when providers omit usage (esp. streaming)."""
    return max(0, len(str(text or "")) // 4)


def estimate_prompt_tokens(prompt: str, system: str = "", few_shot=None) -> int:
    parts = [str(system or ""), str(prompt or "")]
    if isinstance(few_shot, dict):
        parts.append(str(few_shot.get("input") or ""))
        parts.append(str(few_shot.get("output") or ""))
    return max(1, estimate_token_count("".join(parts)))

# Cached Ollama reachability - avoid hammering /api/tags on every sub-call.
_OLLAMA_PROBE_AT: float = 0.0
_OLLAMA_PROBE_OK: bool = False
# A provider answered, with no text in it. Retries look for these words.
EMPTY_REPLY = "(empty response)"
EMPTY_STREAM = "empty stream response"


class StreamRestart(str):
    """Yielded by ``ask_stream`` when a provider broke off and the next one starts over.

    Everything yielded before it belongs to the reply that was thrown away.
    """

_OLLAMA_PROBE_TTL_S = 15.0

# Responses that mean "try the next provider in the chain".
_FAILURE_PREFIXES = (
    "API Error:",
    "[Stream Error:",
    "[All providers failed",
    "[Routing error",
)
_FAILURE_EXACT = {
    "(Local engine error.)",
    "(Local engine error)",
}


def _probe_ollama(timeout_s: float = 1.0) -> bool:
    import requests

    from engine.local_state import accepted_ollama_urls

    # Requests go to the server chosen in Setup, so that is the one that has to answer.
    for url in dict.fromkeys([*(f"{base}/api/tags" for base in accepted_ollama_urls()), ollama_url("/api/tags")]):
        try:
            if requests.get(url, timeout=(0.4, timeout_s)).ok:
                return True
        except Exception:
            continue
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


def _provider_configured(provider: str, kwargs: dict) -> bool:
    """True when this provider has credentials / a reachable endpoint."""
    if provider == "groq":
        key = (kwargs.get("api_key") or "").strip() or (get_key("GROQ_API_KEY") or "")
        return bool(key)
    if provider == "anthropic":
        return bool(get_key("ANTHROPIC_API_KEY"))
    if provider == "openai":
        return bool(get_key("OPENAI_API_KEY"))
    if provider == "gemini":
        return bool(get_key("GEMINI_API_KEY"))
    if provider in OPENAI_COMPAT_PROVIDERS:
        spec = OPENAI_COMPAT_PROVIDERS[provider]
        return bool((get_key(spec.env_key) or "").strip())
    if provider == "ollama":
        return _ollama_available()
    if provider == "local_openai":
        from engine.local_state import acceptance

        row = acceptance()
        return bool(row.get("ready") and str(row.get("provider") or "") == "local_openai")
    return False


def _provider_skip_reason(provider: str, kwargs: dict) -> Optional[str]:
    from engine.llm_router.cooldowns import cooldown_skip_reason

    cooled = cooldown_skip_reason(provider)
    if cooled:
        return cooled
    if not _provider_configured(provider, kwargs):
        return "not configured"
    return None


def _provider_available(provider: str, kwargs: dict) -> bool:
    return _provider_skip_reason(provider, kwargs) is None


def _later_hop_enforces_schema(assignments, kwargs: dict) -> bool:
    from engine.llm_router.capabilities import StructuredOutputTier, resolve_tier

    strong = (StructuredOutputTier.JSON_SCHEMA_STRICT, StructuredOutputTier.FORCED_TOOL_CALL)
    for a in assignments or []:
        if not _provider_available(a.provider, kwargs):
            continue
        if resolve_tier(a.provider, _resolved_model(a, kwargs)) in strong:
            return True
    return False


def _is_failed_response(content: str | None) -> bool:
    if not content or not str(content).strip():
        return True
    text = str(content).strip()
    if text in _FAILURE_EXACT:
        return True
    if is_rate_limit_error(text):
        return True
    return any(text.startswith(p) for p in _FAILURE_PREFIXES)


def _analyst_response_has_json(content: str | None) -> bool:
    """True when an analyst hop returned one JSON object or array."""
    text = str(content or "").strip()
    if not text or _is_failed_response(text):
        return False
    try:
        from engine.analyst.types import _clean_json

        parsed = json.loads(_clean_json(text))
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    return isinstance(parsed, (dict, list))


def _analyst_hop_unusable(task: str, content: str | None) -> bool:
    return str(task or "") == "analyst" and not _analyst_response_has_json(content)


_TRANSIENT_TRANSPORT_MARKERS = (
    "connection error",
    "connection reset",
    "connection aborted",
    "connection refused",
    "connecterror",
    "connect error",
    "timed out",
    "timeout",
    "network failure",
    "network is unreachable",
    "remoteprotocolerror",
    "server disconnected",
)
_TRANSIENT_TRANSPORT_RETRY_S = 0.4


def _is_transient_transport_failure(text: Any) -> bool:
    """True for a connection or timeout blip that is worth one same-hop retry."""
    low = str(text or "").strip().lower()
    if not low or is_rate_limit_error(low):
        return False
    return any(marker in low for marker in _TRANSIENT_TRANSPORT_MARKERS)


def _clip_error_text(text: Any, limit: int = 400) -> str:
    out = " ".join(str(text or "").split())
    if len(out) > limit:
        return out[: limit - 1].rstrip() + "…"
    return out


def _format_exhausted_message(
    task: str,
    *,
    skipped: list[str] | None = None,
    failed: list[str] | None = None,
    last_error: Any = None,
) -> str:
    """User-visible exhaustion: keep the classic prefix, then the actual hops."""
    lines = [f"[All providers failed for task '{task}']"]
    failed_l = [str(item).strip() for item in (failed or []) if str(item).strip()]
    skipped_l = [str(item).strip() for item in (skipped or []) if str(item).strip()]
    if failed_l:
        lines.append("Failed: " + "; ".join(failed_l[:8]))
    if skipped_l:
        lines.append("Skipped: " + "; ".join(skipped_l[:8]))
    last = _clip_error_text(last_error, 400)
    blob = " ".join(failed_l)
    if last and last not in blob:
        lines.append(f"Last error: {last}")
    return "\n".join(lines)


def _record_provider_failure(provider: str, error: str) -> None:
    note_provider_failure(provider, error)


_SCHEMA_KW_KEYS = ("json_schema", "json_schema_name", "json_schema_strict")


def _schema_kw_snapshot(kwargs: dict) -> dict:
    return {key: kwargs[key] for key in _SCHEMA_KW_KEYS if key in kwargs}


def _restore_schema_kw(kwargs: dict, snap: dict) -> None:
    """Put the caller's schema request back and clear a prior hop's Groq downgrade."""
    for key, value in snap.items():
        kwargs[key] = value
    try:
        from engine.provider_json_schema import reset_schema_dropped

        reset_schema_dropped()
    except Exception:
        pass


def _narration_partial_acceptable(text: str) -> bool:
    from engine.narration_panels.quality import narration_turn_acceptance

    ok, _reason = narration_turn_acceptance({}, final_output=text, raw_response=text)
    return bool(ok)


_STREAM_ERROR_SUFFIX_RE = re.compile(r"\n?\[Stream Error:[^\]]*\]\s*$", re.IGNORECASE)


def _split_stream_chunk(text: str, *, started: bool = False) -> tuple[str, Optional[str]]:
    """
    Split a provider stream chunk into safe yieldable text and an optional failure marker.
    Failure markers trigger fallback when no content has been yielded yet.

    A chunk can be a blank line and nothing else, which is part of the reply. Once the
    reply has ``started``, only a marked error counts: a story may speak of a rate limit.
    """
    raw = str(text or "")
    if not raw:
        return "", None
    m = _STREAM_ERROR_SUFFIX_RE.search(raw)
    if m:
        prefix = raw[: m.start()]
        err = m.group(0).strip()
        if prefix.strip():
            return prefix, err
        return "", err
    stripped = raw.strip()
    if not stripped:
        return raw, None
    if stripped.startswith(_FAILURE_PREFIXES) if started else _is_failed_response(stripped):
        return "", stripped
    return raw, None


def _prefix_kwargs_for_call(task: str, hop_prompt: str, kwargs: dict) -> dict:
    from engine.prompt_prefix_cache import narrator_prefix_kwargs_for_hop

    if kwargs.get("enable_prefix_cache") is False:
        return narrator_prefix_kwargs_for_hop(
            task, hop_prompt, enable_prefix_cache=False
        )
    enable = kwargs.get("enable_prefix_cache")
    if enable is None:
        enable = True
    return narrator_prefix_kwargs_for_hop(
        task, hop_prompt, enable_prefix_cache=bool(enable)
    )


_PROVIDER_MODULES = {
    "groq": "engine.engine_groq",
    "ollama": "engine.engine_local",
    "local_openai": "engine.providers.local_openai",
    "anthropic": "engine.engine_anthropic",
    "openai": "engine.engine_openai",
    "gemini": "engine.engine_gemini",
}


# Assignments store 0 for "no product cap". Groq and OpenAI-compatible hops
# otherwise substitute 1024, which cuts an analyst object in half.
# One extraction object with several changes needs more than 4k; 4k was
# truncating JSON mid-object under live models (finish_reason=length).
ANALYST_COMPLETION_WHEN_UNCAPPED = 8192


def _positive_max_tokens(value) -> int | None:
    """``0`` on an assignment means "no explicit cap", not a request for zero tokens."""
    if value is None or value == "":
        return None
    try:
        cap = int(value)
    except (TypeError, ValueError):
        return None
    return cap if cap > 0 else None


def _provider_call_kwargs(assignment: ModelAssignment, kwargs: dict) -> dict:
    """Task defaults, then caller kwargs. Local hops may also get a base URL."""
    call_kwargs = {
        "temperature": assignment.temperature,
        "max_tokens": assignment.max_tokens,
        "model": assignment.model,
        **kwargs,
    }
    cap = _positive_max_tokens(call_kwargs.get("max_tokens"))
    if cap is None:
        call_kwargs.pop("max_tokens", None)
    else:
        call_kwargs["max_tokens"] = cap
    provider = assignment.provider
    if not is_local_provider(provider):
        call_kwargs.pop("local_seconds", None)
    if provider == "openrouter" and assignment.or_model_route:
        call_kwargs["or_model_route"] = list(assignment.or_model_route)
    if provider in ("ollama", "local_openai"):
        from engine.local_accept import base_url_for

        base = base_url_for(provider, str(assignment.model or ""))
        if base:
            call_kwargs["base_url"] = base
    return call_kwargs


def _analyst_call_kwargs(task: str, assignment: ModelAssignment, call_kw: dict) -> dict:
    """An uncapped analyst hop needs room for one whole extraction object."""
    if str(task or "") != "analyst":
        return call_kw
    if _positive_max_tokens(call_kw.get("max_tokens")) is not None:
        return call_kw
    if _positive_max_tokens(getattr(assignment, "max_tokens", None)) is not None:
        return call_kw
    return {**call_kw, "max_tokens": ANALYST_COMPLETION_WHEN_UNCAPPED}


def _provider_ask(provider: str, *, stream: bool):
    """Return ``(fn, pass_provider)``. ``fn`` is None when the provider is unknown."""
    import importlib

    attr = "ask_stream" if stream else "ask"
    if provider in OPENAI_COMPAT_PROVIDERS:
        mod = importlib.import_module("engine.engine_openai_compat")
        return getattr(mod, attr), True
    module_name = _PROVIDER_MODULES.get(provider)
    if not module_name:
        return None, False
    mod = importlib.import_module(module_name)
    return getattr(mod, attr), False


def _invoke_provider(assignment: ModelAssignment, prompt: str, system: str, *, stream: bool, **kwargs):
    fn, pass_provider = _provider_ask(assignment.provider, stream=stream)
    if fn is None:
        return None
    call_kwargs = _provider_call_kwargs(assignment, kwargs)
    if pass_provider:
        return fn(prompt, system, provider=assignment.provider, **call_kwargs)
    return fn(prompt, system, **call_kwargs)


def _call_provider_sync(
    assignment: ModelAssignment,
    prompt: str,
    system: str,
    **kwargs,
) -> tuple[str, int, int, str]:
    """Synchronously call the provider described by *assignment*."""
    result = _invoke_provider(assignment, prompt, system, stream=False, **kwargs)
    if result is None:
        raise ValueError(f"Unknown provider: {assignment.provider!r}")
    return result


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
    Never raises - returns an error tuple on total failure.
    """
    if routing_config is None:
        routing_config = get_routing_config()

    chain = routing_config.get(task)
    if not chain:
        logger.error(f"[llm_router] No config for task '{task}'")
        return f"[Routing error: unknown task '{task}']", 0, 0, ""

    last_error: Optional[Exception] = None
    skipped: list[str] = []
    failed: list[str] = []
    schema_requested = isinstance(kwargs.get("json_schema"), dict) and bool(kwargs.get("json_schema"))
    try:
        from engine.provider_json_schema import reset_schema_dropped

        reset_schema_dropped()
    except Exception:
        pass

    def _finish(assignment, resolved_model, content, p, c, status, so_mode, schema_dropped):
        if skipped or failed:
            logger.info(
                f"[llm_router] task='{task}' using {assignment.provider}/{resolved_model} "
                f"(skipped: {', '.join(skipped)}; failed: {', '.join(failed)})"
            )
        else:
            logger.info(
                f"[llm_router] task='{task}' using {assignment.provider}/{resolved_model}"
            )
        _set_last_llm_route(
            assignment.provider,
            resolved_model,
            task=task,
            skipped=skipped,
            failed=failed,
            structured_output=so_mode,
            schema_dropped=schema_dropped,
        )
        try:
            from engine.llm_debug import record_llm_response

            record_llm_response(
                task,
                content,
                p,
                c,
                status,
                provider=assignment.provider,
                model=resolved_model,
                skipped=skipped,
                failed=failed,
                fallback_used=bool(skipped or failed),
                structured_output=so_mode,
                schema_dropped=schema_dropped,
            )
        except Exception:
            pass
        return content, p, c, status

    # A schema-dropped answer is kept as the fallback result; only a later hop that
    # still enforces the schema is worth an extra call.
    held: Optional[tuple] = None
    schema_snap = _schema_kw_snapshot(kwargs)

    for i, assignment in enumerate(chain.assignments):
        _restore_schema_kw(kwargs, schema_snap)
        skip_reason = _provider_skip_reason(assignment.provider, kwargs)
        if skip_reason:
            skipped.append(f"{assignment.provider} ({skip_reason})")
            continue

        try:
            from engine.model_context import fit_prompt_for_hop

            hop_prompt, _fit_dbg = fit_prompt_for_hop(
                prompt,
                task,
                provider=assignment.provider,
                model=_resolved_model(assignment, kwargs),
                system_text=system,
                max_tokens=kwargs.get("max_tokens") or assignment.max_tokens,
            )
            # Merge into one dict: ``f(**a, **b)`` raises if both share a key
            # (e.g. caller already set enable_prefix_cache from token_economy).
            prefix_kw = _prefix_kwargs_for_call(task, hop_prompt, kwargs)
            call_kw = _analyst_call_kwargs(task, assignment, {**kwargs, **prefix_kw})
            transport_attempt = 0
            while True:
                transport_attempt += 1
                content, p, c, status = _call_provider_sync(
                    assignment, hop_prompt, system, **call_kw
                )
                content = without_thoughts(content)
                if (
                    transport_attempt < 2
                    and _is_failed_response(content)
                    and _is_transient_transport_failure(content)
                ):
                    logger.info(
                        "[llm_router] task=%r %s/%s transient transport failure; retrying once",
                        task,
                        assignment.provider,
                        assignment.model,
                    )
                    time.sleep(_TRANSIENT_TRANSPORT_RETRY_S)
                    continue
                break
            if _is_failed_response(content) or _analyst_hop_unusable(task, content):
                err_text = (content or EMPTY_REPLY)[:240]
                if _analyst_hop_unusable(task, content) and not _is_failed_response(content):
                    err_text = "analyst response was not valid JSON"
                _record_provider_failure(assignment.provider, err_text)
                raise RuntimeError(err_text)
            resolved_model = _resolved_model(assignment, kwargs)
            schema_dropped = False
            try:
                from engine.provider_json_schema import consume_schema_dropped

                schema_dropped = consume_schema_dropped()
            except Exception:
                schema_dropped = False
            from engine.llm_router.capabilities import structured_output_mode

            so_mode = structured_output_mode(
                assignment.provider,
                resolved_model,
                schema_requested=schema_requested,
                schema_dropped=schema_dropped,
            )
            if schema_requested and schema_dropped and _later_hop_enforces_schema(
                chain.assignments[i + 1 :], kwargs
            ):
                if held is None:
                    held = (assignment, resolved_model, content, p, c, status, so_mode, schema_dropped)
                failed.append(f"{assignment.provider}/{resolved_model}: schema_dropped")
                continue
            _capture_provider_reasoning()
            return _finish(assignment, resolved_model, content, p, c, status, so_mode, schema_dropped)
        except Exception as e:
            last_error = e
            err_text = _clip_error_text(e, 400) or type(e).__name__
            _record_provider_failure(assignment.provider, err_text)
            failed.append(f"{assignment.provider}/{assignment.model}: {err_text}")
            has_more = any(
                _provider_available(a.provider, kwargs)
                for a in chain.assignments[i + 1 :]
            )
            short = f"{assignment.provider}/{assignment.model}: {err_text[:160]}"
            if has_more:
                logger.debug("[llm_router] task=%r %s (trying next)", task, short)
            else:
                logger.warning("[llm_router] task=%r %s", task, short)

    if held is not None:
        return _finish(*held)

    if skipped:
        logger.error(
            f"[llm_router] task='{task}' exhausted fallbacks. "
            f"Skipped (no key/endpoint): {', '.join(skipped)}. Last: {last_error}"
        )
    else:
        logger.error(f"[llm_router] task='{task}' exhausted all fallbacks. Last: {last_error}")
    fail_msg = _format_exhausted_message(
        task, skipped=skipped, failed=failed, last_error=last_error
    )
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
    Async version - wraps ask_sync in asyncio.to_thread so it doesn't block
    the event loop.  Returns (content, prompt_tokens, completion_tokens, status).

    The worker thread's scratchpad and route are copied back into this context
    so the caller can read ``get_last_reasoning`` and ``get_last_llm_route``
    after the await. ``asyncio.to_thread`` does not publish ContextVar writes
    back to the caller.
    """
    box: dict[str, Any] = {}

    def _run():
        out = ask_sync(task, prompt, system, routing_config, **kwargs)
        box["reasoning"] = get_last_reasoning()
        box["route"] = get_last_llm_route()
        return out

    result = await asyncio.to_thread(_run)
    _last_reasoning.set(box.get("reasoning") or "")
    route = box.get("route")
    _last_llm_route.set(dict(route) if isinstance(route, dict) else None)
    return result

async def _call_provider_stream(assignment, prompt, system, **kwargs):
    result = _invoke_provider(assignment, prompt, system, stream=True, **kwargs)
    if result is not None:
        return result

    async def _fallback_stream():
        yield f"API Error: stream not supported for provider '{assignment.provider}'"

    return _fallback_stream()

async def ask_stream(
    task: str,
    prompt: str,
    system: str = "",
    routing_config: Optional[dict] = None,
    **kwargs,
):
    clear_last_stream_usage()
    diagnostics = kwargs.pop("diagnostics", None)
    if routing_config is None:
        routing_config = get_routing_config()

    chain = routing_config.get(task)
    if not chain:
        logger.error(f"[llm_router] No config for task '{task}'")
        yield f"[Routing error: unknown task '{task}']"
        return

    last_error: Optional[Exception] = None
    skipped: list[str] = []
    stream_fallback_log: list[dict[str, str]] = []
    schema_requested = isinstance(kwargs.get("json_schema"), dict) and bool(kwargs.get("json_schema"))
    try:
        from engine.provider_json_schema import reset_schema_dropped

        reset_schema_dropped()
    except Exception:
        pass

    schema_snap = _schema_kw_snapshot(kwargs)

    for i, assignment in enumerate(chain.assignments):
        _restore_schema_kw(kwargs, schema_snap)
        skip_reason = _provider_skip_reason(assignment.provider, kwargs)
        if skip_reason:
            skipped.append(f"{assignment.provider} ({skip_reason})")
            continue

        transport_attempt = 0
        hop_finished = False
        next_hop = False
        while not hop_finished:
            transport_attempt += 1
            yielded = False
            hop_buf: list[str] = []
            try:
                from engine.model_context import fit_prompt_for_hop

                hop_prompt, _fit_dbg = fit_prompt_for_hop(
                    prompt,
                    task,
                    provider=assignment.provider,
                    model=_resolved_model(assignment, kwargs),
                    system_text=system,
                    max_tokens=kwargs.get("max_tokens") or assignment.max_tokens,
                )
                # Same merge as ask_sync — overlapping keys in ``f(**a, **b)`` raise.
                prefix_kw = _prefix_kwargs_for_call(task, hop_prompt, kwargs)
                call_kw = _analyst_call_kwargs(task, assignment, {**kwargs, **prefix_kw})
                stream = await _call_provider_stream(
                    assignment, hop_prompt, system, **call_kw
                )
                thoughts = ThoughtFilter()
                async for chunk in stream:
                    safe, failure = _split_stream_chunk(chunk, started=yielded)
                    restart, safe = thoughts.feed(safe)
                    if restart:
                        hop_buf.clear()
                        yielded = False
                        yield StreamRestart()
                    if safe and not yielded and not safe.strip():
                        continue
                    if safe and not yielded and _is_failed_response(safe):
                        _record_provider_failure(assignment.provider, safe)
                        raise RuntimeError(safe[:240])
                    if failure and not safe and not yielded:
                        _record_provider_failure(assignment.provider, failure)
                        raise RuntimeError(failure)
                    if safe:
                        hop_buf.append(safe)
                        yielded = True
                        yield safe
                    if failure:
                        raise RuntimeError(failure)

                tail = thoughts.rest()
                if tail and yielded:
                    hop_buf.append(tail)
                    yield tail
                if not yielded:
                    raise RuntimeError(EMPTY_STREAM)

                resolved_model = _resolved_model(assignment, kwargs)
                schema_dropped = False
                try:
                    from engine.provider_json_schema import consume_schema_dropped

                    schema_dropped = consume_schema_dropped()
                except Exception:
                    schema_dropped = False
                from engine.llm_router.capabilities import structured_output_mode

                so_mode = structured_output_mode(
                    assignment.provider,
                    resolved_model,
                    schema_requested=schema_requested,
                    schema_dropped=schema_dropped,
                )
                _set_last_llm_route(
                    assignment.provider,
                    resolved_model,
                    task=task,
                    skipped=skipped,
                    failed=[
                        f"{e.get('failed_provider')}: {e.get('error', '')[:80]}"
                        for e in stream_fallback_log
                    ],
                    structured_output=so_mode,
                    schema_dropped=schema_dropped,
                )
                if stream_fallback_log:
                    logger.info(
                        "[llm_router] task=%r using %s/%s (stream, after %d fallback(s))",
                        task,
                        assignment.provider,
                        resolved_model,
                        len(stream_fallback_log),
                    )
                    if isinstance(diagnostics, dict):
                        diagnostics.setdefault("stream_fallback_applied", []).extend(stream_fallback_log)
                else:
                    logger.info(
                        f"[llm_router] task='{task}' using {assignment.provider}/{resolved_model} (stream)"
                    )
                if isinstance(diagnostics, dict) and skipped:
                    diagnostics.setdefault("provider_skipped", []).extend(skipped)
                return
            except Exception as e:
                if (
                    transport_attempt < 2
                    and not yielded
                    and _is_transient_transport_failure(str(e))
                ):
                    logger.info(
                        "[llm_router] task=%r %s/%s transient transport failure; retrying once",
                        task,
                        assignment.provider,
                        assignment.model,
                    )
                    await asyncio.sleep(_TRANSIENT_TRANSPORT_RETRY_S)
                    continue
                last_error = e
                _record_provider_failure(assignment.provider, str(e))
                resolved_model = _resolved_model(assignment, kwargs)
                entry = {
                    "task": task,
                    "failed_provider": assignment.provider,
                    "failed_model": resolved_model,
                    "error": str(e)[:240],
                }
                stream_fallback_log.append(entry)
                try:
                    from engine.llm_debug import record_llm_response

                    record_llm_response(
                        task,
                        entry["error"],
                        0,
                        0,
                        "failed",
                        provider=assignment.provider,
                        model=resolved_model,
                    )
                except Exception:
                    pass
                if yielded:
                    partial = "".join(hop_buf)
                    has_more = any(
                        _provider_available(a.provider, kwargs)
                        for a in chain.assignments[i + 1 :]
                    )
                    keep_partial = task != "narrator" or _narration_partial_acceptable(partial)
                    if keep_partial or not has_more:
                        # A usable partial is the turn. A bad partial with no hop left
                        # still stops here so two answers are not spliced together.
                        if task == "narrator" and keep_partial and has_more:
                            logger.info(
                                "[llm_router] task=%r %s/%s partial narration kept",
                                task,
                                assignment.provider,
                                resolved_model,
                            )
                        else:
                            logger.warning(
                                "[llm_router] task=%r %s/%s stream failed after partial output; not falling back",
                                task,
                                assignment.provider,
                                resolved_model,
                            )
                        _set_last_llm_route(
                            assignment.provider,
                            resolved_model,
                            task=task,
                            skipped=skipped,
                            failed=[
                                f"{f.get('failed_provider')}: {f.get('error', '')[:80]}"
                                for f in stream_fallback_log[:-1]
                            ],
                        )
                        if isinstance(diagnostics, dict):
                            if task == "narrator" and keep_partial:
                                diagnostics["stream_partial_kept"] = dict(entry)
                            else:
                                diagnostics["stream_interrupted"] = dict(entry)
                            if stream_fallback_log[:-1]:
                                diagnostics.setdefault("stream_fallback_applied", []).extend(
                                    stream_fallback_log[:-1]
                                )
                            if skipped:
                                diagnostics.setdefault("provider_skipped", []).extend(skipped)
                        return
                    logger.warning(
                        "[llm_router] task=%r %s/%s partial narration discarded; trying next hop",
                        task,
                        assignment.provider,
                        resolved_model,
                    )
                    if isinstance(diagnostics, dict):
                        diagnostics.setdefault("stream_partial_discarded", []).append(dict(entry))
                    yield StreamRestart()
                    next_hop = True
                    hop_finished = True
                    break
                has_more = any(
                    _provider_available(a.provider, kwargs)
                    for a in chain.assignments[i + 1 :]
                )
                short = f"{assignment.provider}/{resolved_model} (stream): {type(e).__name__}"
                if has_more:
                    logger.debug("[llm_router] task=%r %s (trying next)", task, short)
                else:
                    logger.warning("[llm_router] task=%r %s", task, short)
                hop_finished = True
        if next_hop:
            continue

    if isinstance(diagnostics, dict) and stream_fallback_log:
        diagnostics.setdefault("stream_fallback_applied", []).extend(stream_fallback_log)
    if isinstance(diagnostics, dict) and skipped:
        diagnostics.setdefault("provider_skipped", []).extend(skipped)
        cooldowns = active_cooldowns()
        if cooldowns:
            diagnostics["provider_cooldowns_s"] = cooldowns

    failed_hops = [
        f"{e.get('failed_provider')}/{e.get('failed_model')}: {_clip_error_text(e.get('error'), 240)}"
        for e in stream_fallback_log
        if isinstance(e, dict)
    ]
    yield _format_exhausted_message(
        task,
        skipped=skipped,
        failed=failed_hops,
        last_error=last_error,
    )


# --- Analyst / classifier ask wrappers (formerly analyst_routing) ---


def _accumulate_usage(sink: Optional[dict], task: str, p_tok: Any, c_tok: Any) -> None:
    if sink is None:
        return
    try:
        p_i, c_i = int(p_tok or 0), int(c_tok or 0)
    except (TypeError, ValueError):
        return
    sink["prompt_tokens"] = int(sink.get("prompt_tokens") or 0) + p_i
    sink["completion_tokens"] = int(sink.get("completion_tokens") or 0) + c_i
    sink["calls"] = int(sink.get("calls") or 0) + 1
    by_task = sink.setdefault("by_task", {})
    row = by_task.setdefault(task, {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0})
    row["prompt_tokens"] += p_i
    row["completion_tokens"] += c_i
    row["calls"] += 1


def _make_task_ask_fn(task: str, routing_cfg: Any, usage: Optional[dict]) -> Callable:
    def task_fn(prompt, system="", **kw):
        content, p_tok, c_tok, status = ask_sync(
            task, prompt, system, routing_config=routing_cfg, **kw
        )
        _accumulate_usage(usage, task, p_tok, c_tok)
        return content, p_tok, c_tok, status

    return task_fn


def make_analyst_ask_fns(routing_cfg: Any, usage: Optional[dict] = None) -> Callable:
    """Analyst ask fn that reports real usage.

    These wrappers used to discard the provider's token counts, so every analyst and
    validator call was billed to the user but shown as zero in turn diagnostics — on a
    deferred-analyst turn that is a large slice of the actual spend. ``usage`` is an
    optional dict the caller owns; totals accumulate into it across calls.
    """
    return _make_task_ask_fn("analyst", routing_cfg, usage)


def make_style_steering_ask_fn(routing_cfg: Any = None, usage: Optional[dict] = None) -> Callable:
    """Fast-chain summarizer. Separate from analyst so extract stays isolated."""
    return _make_task_ask_fn("style_steering", routing_cfg, usage)


def make_classifier_ask_fns(routing_cfg: Any, usage: Optional[dict] = None) -> Callable:
    return _make_task_ask_fn("classifier", routing_cfg, usage)


def apply_classification_to_diagnostics(diagnostics: dict, analyst_out: dict) -> None:
    clf = analyst_out.get("classification")
    if clf:
        diagnostics["classifier"] = clf

