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
import os
import re
import time
from contextvars import ContextVar
from typing import Any, Callable, Optional

from engine.keys import get_key, ollama_url
from engine.llm_router.cooldowns import (
    active_cooldowns,
    clear_provider_cooldown,
    cooldown_remaining_s,
    is_rate_limit_error,
    note_provider_failure,
    provider_in_cooldown,
)
from engine.model_config import ModelAssignment, get_routing_config
from engine.openai_compat_config import OPENAI_COMPAT_PROVIDERS

logger = logging.getLogger(__name__)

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
    if provider_in_cooldown(provider):
        remaining = cooldown_remaining_s(provider)
        return f"rate limited ({remaining:.0f}s)"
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


def _split_stream_chunk(text: str) -> tuple[str, Optional[str]]:
    """
    Split a provider stream chunk into safe yieldable text and an optional failure marker.
    Failure markers trigger fallback when no content has been yielded yet.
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
    if _is_failed_response(stripped):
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
    if assignment.provider == "openrouter" and assignment.or_model_route:
        call_kwargs["or_model_route"] = list(assignment.or_model_route)

    if provider == "groq":
        from engine.engine_groq import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider in ("ollama", "local_openai"):
        from engine.local_accept import base_url_for

        base = base_url_for(provider, str(assignment.model or ""))
        if base:
            call_kwargs["base_url"] = base
    if provider == "ollama":
        from engine.engine_local import ask as _ask
        return _ask(prompt, system, **call_kwargs)
    if provider == "local_openai":
        from engine.providers.local_openai import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider == "anthropic":
        from engine.engine_anthropic import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider == "openai":
        from engine.engine_openai import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider == "gemini":
        from engine.engine_gemini import ask as _ask
        return _ask(prompt, system, **call_kwargs)

    if provider in OPENAI_COMPAT_PROVIDERS:
        from engine.engine_openai_compat import ask as _ask_compat
        return _ask_compat(prompt, system, provider=provider, **call_kwargs)

    raise ValueError(f"Unknown provider: {provider!r}")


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
            call_kw = {**kwargs, **prefix_kw}
            content, p, c, status = _call_provider_sync(
                assignment, hop_prompt, system, **call_kw
            )
            if _is_failed_response(content):
                err_text = (content or "(empty response)")[:240]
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
    if assignment.provider == "openrouter" and assignment.or_model_route:
        call_kwargs["or_model_route"] = list(assignment.or_model_route)
    if provider == "groq":
        from engine.engine_groq import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider in ("ollama", "local_openai"):
        from engine.local_accept import base_url_for

        base = base_url_for(provider, str(assignment.model or ""))
        if base:
            call_kwargs["base_url"] = base
    if provider == "ollama":
        from engine.engine_local import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "local_openai":
        from engine.providers.local_openai import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "anthropic":
        from engine.engine_anthropic import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "gemini":
        from engine.engine_gemini import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "openai":
        from engine.engine_openai import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider in OPENAI_COMPAT_PROVIDERS:
        from engine.engine_openai_compat import ask_stream as _ask_compat_stream
        return _ask_compat_stream(prompt, system, provider=provider, **call_kwargs)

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
            call_kw = {**kwargs, **prefix_kw}
            stream = await _call_provider_stream(
                assignment, hop_prompt, system, **call_kw
            )
            async for chunk in stream:
                safe, failure = _split_stream_chunk(chunk)
                if safe and not yielded and _is_failed_response(safe):
                    _record_provider_failure(assignment.provider, safe)
                    raise RuntimeError(safe[:240])
                if failure and not safe and not yielded:
                    _record_provider_failure(assignment.provider, failure)
                    raise RuntimeError(failure)
                if safe:
                    hop_buf.append(safe)
                    yielded = True
                if failure:
                    raise RuntimeError(failure)

            if not yielded:
                raise RuntimeError("empty stream response")
            for piece in hop_buf:
                yield piece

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
                    for piece in hop_buf:
                        yield piece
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
                hop_buf.clear()
                continue
            has_more = any(
                _provider_available(a.provider, kwargs)
                for a in chain.assignments[i + 1 :]
            )
            short = f"{assignment.provider}/{resolved_model} (stream): {type(e).__name__}"
            if has_more:
                logger.debug("[llm_router] task=%r %s (trying next)", task, short)
            else:
                logger.warning("[llm_router] task=%r %s", task, short)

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


def make_analyst_ask_fns(routing_cfg: Any, usage: Optional[dict] = None) -> Callable:
    """Analyst ask fn that reports real usage.

    These wrappers used to discard the provider's token counts, so every analyst and
    validator call was billed to the user but shown as zero in turn diagnostics — on a
    deferred-analyst turn that is a large slice of the actual spend. ``usage`` is an
    optional dict the caller owns; totals accumulate into it across calls.
    """

    def analyst_fn(prompt, system="", **kw):
        content, p_tok, c_tok, status = ask_sync(
            "analyst", prompt, system, routing_config=routing_cfg, **kw
        )
        _accumulate_usage(usage, "analyst", p_tok, c_tok)
        return content, p_tok, c_tok, status

    return analyst_fn


def make_style_steering_ask_fn(routing_cfg: Any = None, usage: Optional[dict] = None) -> Callable:
    """Fast-chain summarizer. Separate from analyst so extract stays isolated."""

    def style_fn(prompt, system="", **kw):
        content, p_tok, c_tok, status = ask_sync(
            "style_steering", prompt, system, routing_config=routing_cfg, **kw
        )
        _accumulate_usage(usage, "style_steering", p_tok, c_tok)
        return content, p_tok, c_tok, status

    return style_fn


def make_classifier_ask_fns(routing_cfg: Any, usage: Optional[dict] = None) -> Callable:
    def classifier_fn(prompt, system="", **kw):
        content, p_tok, c_tok, status = ask_sync(
            "classifier", prompt, system, routing_config=routing_cfg, **kw
        )
        _accumulate_usage(usage, "classifier", p_tok, c_tok)
        return content, p_tok, c_tok, status

    return classifier_fn


def apply_classification_to_diagnostics(diagnostics: dict, analyst_out: dict) -> None:
    clf = analyst_out.get("classification")
    if clf:
        diagnostics["classifier"] = clf

