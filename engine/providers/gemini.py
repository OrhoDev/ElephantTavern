"""
Google AI Studio (Gemini) provider - thin wrapper around the unified google-genai SDK.
Returns the same 4-tuple (content, prompt_tokens, completion_tokens, status)
as other engine modules so all callers are uniform.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import contextmanager

from engine.keys import get_key

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash"
TEMPERATURE = 0.5
_STREAM_SENTINEL = object()
# Sync generate_content has no per-chunk idle timer, so that client gets a
# deadline. Streaming keeps the first-token and idle timers below. A client
# timeout is also sent to Google as X-Server-Timeout and would cut a long
# narration, so the stream client must not carry this value.
_SYNC_HTTP_TIMEOUT_MS = 60_000


def _stream_first_token_timeout_s() -> float:
    raw = str(os.environ.get("ET_GEMINI_STREAM_FIRST_TOKEN_S") or "12").strip()
    try:
        return max(3.0, float(raw))
    except ValueError:
        return 12.0


def _stream_idle_timeout_s() -> float:
    raw = str(os.environ.get("ET_GEMINI_STREAM_IDLE_S") or "60").strip()
    try:
        return max(5.0, float(raw))
    except ValueError:
        return 60.0


def _safety_threshold_enum(types_mod):
    """Always least-restrictive. Product policy is uncensored chats."""
    block = types_mod.HarmBlockThreshold
    return getattr(block, "BLOCK_NONE", getattr(block, "OFF", block.BLOCK_ONLY_HIGH))


def _safety_categories(types_mod):
    harm = types_mod.HarmCategory
    names = (
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
        "HARM_CATEGORY_CIVIC_INTEGRITY",
    )
    out = []
    for name in names:
        cat = getattr(harm, name, None)
        if cat is not None:
            out.append(cat)
    return out


def _safety_settings():
    from google.genai import types

    threshold = _safety_threshold_enum(types)
    return [
        types.SafetySetting(category=cat, threshold=threshold)
        for cat in _safety_categories(types)
    ]


def _build_contents(prompt: str, few_shot=None, *, volatile_only: bool = False) -> list:
    from google.genai import types

    contents = []
    if few_shot:
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part(text=str(few_shot["input"]))],
            )
        )
        contents.append(
            types.Content(
                role="model",
                parts=[types.Part(text=str(few_shot["output"]))],
            )
        )
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part(text=prompt)],
        )
    )
    return contents


def _prepare_gemini_prefix_request(
    client,
    *,
    prompt: str,
    system: str,
    model_id: str,
    few_shot,
    kwargs: dict,
) -> tuple[str, dict | None, dict]:
    """Return (user_prompt, cached_content_name|None, cache_debug)."""
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)

    from engine.prompt_prefix_cache import (
        combine_prompt_parts,
        gemini_cached_content_name,
        prefix_cache_fingerprint,
        should_use_prefix_cache,
    )

    cache_debug: dict = {}
    cache_name = None
    use_cache = should_use_prefix_cache(
        enabled=bool(enable_prefix_cache),
        stable=str(prompt_stable or ""),
        volatile=str(prompt_volatile or ""),
        few_shot=few_shot,
    )
    user_prompt = str(prompt or "")
    if use_cache and prompt_stable is not None and prompt_volatile is not None:
        fp = prefix_cache_fingerprint(
            provider="gemini",
            model=model_id,
            system=system,
            stable_prefix=str(prompt_stable),
        )
        cache_name, cache_debug = gemini_cached_content_name(
            client,
            model_id=model_id,
            system=system,
            stable_prefix=str(prompt_stable),
            fingerprint=fp,
        )
        if cache_name:
            user_prompt = str(prompt_volatile)
        else:
            user_prompt = combine_prompt_parts(str(prompt_stable), str(prompt_volatile))
    elif prompt_stable is not None and prompt_volatile is not None:
        user_prompt = combine_prompt_parts(str(prompt_stable), str(prompt_volatile))
    return user_prompt, cache_name, cache_debug


def _gemini_status_json(usage, extra: dict | None = None) -> str:
    import json

    from engine.prompt_prefix_cache import gemini_usage_cache_fields

    payload = {**gemini_usage_cache_fields(usage)}
    if extra:
        payload.update(extra)
    if not payload:
        return ""
    return json.dumps(payload)


def _is_thinking_capable_model(model_id: str) -> bool:
    m = str(model_id or "").strip().lower()
    if not m:
        return False
    return any(tok in m for tok in ("2.5", "2-5", "gemini-3", "gemini3"))


def _rejects_legacy_thinking_budget(model_id: str) -> bool:
    """Gemini 3.6 / Flash-Lite reject thinking_budget=0 with HTTP 400."""
    m = str(model_id or "").strip().lower()
    if not m:
        return False
    if "gemini-3.6" in m or "gemini-3-6" in m:
        return True
    # 3.5 / 3.1 / preview Flash-Lite IDs
    if "flash-lite" in m or "flash_lite" in m:
        return True
    return False


def _rejects_sampling_params(model_id: str) -> bool:
    """Some Gemini 3.x IDs return INVALID_ARGUMENT when temperature/top_p are set."""
    return _rejects_legacy_thinking_budget(model_id)


def _build_config(
    system: str,
    temperature: float,
    max_tokens: int | None,
    top_p=None,
    *,
    model_id: str = "",
    **kwargs,
):
    from google.genai import types
    from engine.provider_json_schema import coerce_gemini_json_schema, pop_json_schema_kwargs

    config_kw: dict = {
        "safety_settings": _safety_settings(),
    }
    try:
        cap = int(max_tokens) if max_tokens is not None else 0
    except (TypeError, ValueError):
        cap = 0
    if cap > 0:
        config_kw["max_output_tokens"] = cap
    if not _rejects_sampling_params(model_id):
        config_kw["temperature"] = float(temperature)
        if top_p is not None:
            try:
                config_kw["top_p"] = float(top_p)
            except (TypeError, ValueError):
                pass
    if _is_thinking_capable_model(model_id):
        if _rejects_legacy_thinking_budget(model_id):
            # Flash-Lite / 3.6 reject thinking_budget=0; still ask not to surface thoughts.
            config_kw["thinking_config"] = types.ThinkingConfig(include_thoughts=False)
        else:
            # Thinking models can burn the entire output budget internally, yielding ~30 visible tokens.
            config_kw["thinking_config"] = types.ThinkingConfig(
                thinking_budget=0,
                include_thoughts=False,
            )
    if system:
        config_kw["system_instruction"] = system
    schema, _schema_name, _strict = pop_json_schema_kwargs(kwargs)
    if schema:
        config_kw["response_mime_type"] = "application/json"
        config_kw["response_schema"] = coerce_gemini_json_schema(schema)
    seed = kwargs.pop("seed", None)
    if seed is not None:
        try:
            config_kw["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    # Flash rejects frequency_penalty / presence_penalty ("Penalty is not enabled").
    kwargs.pop("frequency_penalty", None)
    kwargs.pop("presence_penalty", None)
    if not _rejects_sampling_params(model_id):
        raw_k = kwargs.pop("top_k", None)
        if raw_k is not None:
            try:
                config_kw["top_k"] = max(1, int(raw_k))
            except (TypeError, ValueError):
                pass
    return types.GenerateContentConfig(**config_kw)


def _iter_response_parts(response) -> list:
    """Content parts without touching Response.text / .parsed (those warn on signatures)."""
    try:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return []
        content = getattr(candidates[0], "content", None)
        return list(getattr(content, "parts", None) or [])
    except Exception:
        return []


def _extract_visible_text(response) -> str:
    """Concatenate visible text parts; skip thought bubbles and SDK .text warnings."""
    parts = _iter_response_parts(response)
    if not parts:
        return ""
    return "".join(
        str(getattr(part, "text", "") or "")
        for part in parts
        if not getattr(part, "thought", False)
    )


def _extract_visible_chunk_text(chunk) -> str:
    """Stream chunk text without google.genai's non-text-parts warning."""
    return _extract_visible_text(chunk)


class _SuppressGeminiPartWarnings(logging.Filter):
    """Drop SDK noise when response_schema auto-parses parts that carry thought_signature."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "non-text parts in the response" not in msg


@contextmanager
def _gemini_part_warning_silence():
    """Mute the SDK warn fired while GenerateContentResponse attaches .parsed."""
    log = logging.getLogger("google.genai.types")
    filt = _SuppressGeminiPartWarnings()
    log.addFilter(filt)
    try:
        yield
    finally:
        log.removeFilter(filt)


def _chunk_finish_reason(chunk) -> str:
    try:
        candidates = getattr(chunk, "candidates", None) or []
        if not candidates:
            return ""
        reason = getattr(candidates[0], "finish_reason", None)
        return str(reason or "").strip()
    except Exception:
        return ""


def _usage_counts(response) -> tuple[int, int]:
    usage = getattr(response, "usage_metadata", None)
    if not usage:
        return 0, 0
    p_tok = getattr(usage, "prompt_token_count", 0) or 0
    c_tok = getattr(usage, "candidates_token_count", 0) or 0
    return int(p_tok), int(c_tok)


_PREFIX_CACHE_KWARGS = ("prompt_stable", "prompt_volatile", "enable_prefix_cache")


def _user_prompt_without_cache(prompt: str, kwargs: dict) -> str:
    """Full prompt when prefix-cache setup does not finish."""
    stable = kwargs.get("prompt_stable")
    volatile = kwargs.get("prompt_volatile")
    if stable is not None and volatile is not None:
        from engine.prompt_prefix_cache import combine_prompt_parts

        return combine_prompt_parts(str(stable), str(volatile))
    return str(prompt or "")


def _drop_prefix_cache_kwargs(kwargs: dict) -> None:
    for key in _PREFIX_CACHE_KWARGS:
        kwargs.pop(key, None)


def _client(api_key: str = "", *, timeout_ms: int | None = None):
    from google import genai

    key = (api_key or "").strip() or get_key("GEMINI_API_KEY") or ""
    if not key:
        return None, "API Error: No GEMINI_API_KEY configured."
    kwargs: dict = {"api_key": key}
    if timeout_ms:
        from google.genai import types

        # Milliseconds. A stalled sync call fails into the next hop.
        kwargs["http_options"] = types.HttpOptions(timeout=int(timeout_ms))
    return genai.Client(**kwargs), ""


def ask(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    top_p=None,
    model: str | None = None,
    api_key: str = "",
    **kwargs,
) -> tuple[str, int, int, str]:
    client, err = _client(api_key, timeout_ms=_SYNC_HTTP_TIMEOUT_MS)
    if client is None:
        return err, 0, 0, ""

    try:
        from google import genai  # noqa: F401
    except ImportError:
        return (
            "API Error: 'google-genai' package not installed. Run: pip install google-genai",
            0,
            0,
            "",
        )

    model_id = (model or "").strip() or DEFAULT_MODEL
    temp = TEMPERATURE if temperature is None else float(temperature)
    mt = 1024 if max_tokens is None else int(max_tokens)
    if mt <= 0:
        mt = None
    kw_copy = dict(kwargs)
    user_prompt, cache_name, cache_debug = _prepare_gemini_prefix_request(
        client,
        prompt=prompt,
        system=system,
        model_id=model_id,
        few_shot=few_shot,
        kwargs=kw_copy,
    )

    config = _build_config(system, temp, mt, top_p=top_p, model_id=model_id, **kw_copy)
    if cache_name:
        config.cached_content = cache_name

    contents = _build_contents(user_prompt, few_shot)

    try:
        with _gemini_part_warning_silence():
            response = client.models.generate_content(
                model=model_id,
                contents=contents,
                config=config,
            )
        content = _extract_visible_text(response).strip()
        if not content:
            block_reason = getattr(response, "prompt_feedback", None)
            if block_reason:
                return f"API Error: Content blocked ({block_reason})", 0, 0, ""
            return "API Error: Empty response from Gemini", 0, 0, ""
        p_tok, c_tok = _usage_counts(response)
        usage = getattr(response, "usage_metadata", None)
        from engine.prompt_prefix_cache import status_with_length_finish

        finish = ""
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            finish = getattr(candidates[0], "finish_reason", None)
        status = status_with_length_finish(_gemini_status_json(usage, cache_debug), str(finish or ""))
        logger.debug(f"[GEMINI] {model_id} → {p_tok}P / {c_tok}C")
        return content, p_tok, c_tok, status
    except Exception as e:
        logger.error(f"[GEMINI] {type(e).__name__}: {e}")
        return f"API Error: {e}", 0, 0, ""


async def ask_stream(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    top_p=None,
    model: str | None = None,
    api_key: str = "",
    **kwargs,
):
    client, err = _client(api_key)
    if client is None:
        yield err
        return

    try:
        from google import genai  # noqa: F401
    except ImportError:
        yield "API Error: 'google-genai' package not installed."
        return

    model_id = (model or "").strip() or DEFAULT_MODEL
    temp = TEMPERATURE if temperature is None else float(temperature)
    mt = 1024 if max_tokens is None else int(max_tokens)
    if mt <= 0:
        mt = None
    kw_copy = dict(kwargs)
    # Cache creation is a separate HTTP call. It must not use the stream
    # client: that client has no deadline, and a stalled caches.create would
    # sit on the turn before the first-token timer starts. A failed cache
    # falls through to the full prompt.
    cache_client, _cache_err = _client(api_key, timeout_ms=_SYNC_HTTP_TIMEOUT_MS)
    prep_client = cache_client if cache_client is not None else client
    prep_kwargs = dict(kw_copy)

    def _prepare():
        return _prepare_gemini_prefix_request(
            prep_client,
            prompt=prompt,
            system=system,
            model_id=model_id,
            few_shot=few_shot,
            kwargs=prep_kwargs,
        )

    try:
        user_prompt, cache_name, _cache_debug = await asyncio.wait_for(
            asyncio.to_thread(_prepare),
            timeout=(_SYNC_HTTP_TIMEOUT_MS / 1000) + 5,
        )
    except asyncio.TimeoutError:
        logger.error("[GEMINI STREAM] prefix cache timed out; continuing without it")
        user_prompt = _user_prompt_without_cache(prompt, kw_copy)
        cache_name = None
    _drop_prefix_cache_kwargs(kw_copy)
    config = _build_config(system, temp, mt, top_p=top_p, model_id=model_id, **kw_copy)
    if cache_name:
        config.cached_content = cache_name
    contents = _build_contents(user_prompt, few_shot)

    try:
        from engine.llm_router import set_last_stream_usage

        first_s = _stream_first_token_timeout_s()
        idle_s = _stream_idle_timeout_s()

        def _open_stream():
            return client.models.generate_content_stream(
                model=model_id,
                contents=contents,
                config=config,
            )

        # SDK stream I/O is blocking; run off the event loop so play NDJSON
        # can keep flushing and failover is not stuck for tens of seconds.
        try:
            stream = await asyncio.wait_for(asyncio.to_thread(_open_stream), timeout=first_s)
        except asyncio.TimeoutError:
            msg = f"timeout opening stream after {first_s:.0f}s"
            logger.error("[GEMINI STREAM] %s model=%s", msg, model_id)
            yield f"\n[Stream Error: {msg}]"
            return

        it = iter(stream)

        def _next_chunk():
            try:
                return next(it)
            except StopIteration:
                return _STREAM_SENTINEL

        last_p, last_c = 0, 0
        last_finish = ""
        got_chunk = False
        with _gemini_part_warning_silence():
            while True:
                timeout = first_s if not got_chunk else idle_s
                try:
                    chunk = await asyncio.wait_for(
                        asyncio.to_thread(_next_chunk),
                        timeout=timeout,
                    )
                except asyncio.TimeoutError:
                    phase = "first token" if not got_chunk else "next chunk"
                    msg = f"timeout waiting for {phase} after {timeout:.0f}s"
                    logger.error("[GEMINI STREAM] %s model=%s", msg, model_id)
                    yield f"\n[Stream Error: {msg}]"
                    return
                if chunk is _STREAM_SENTINEL:
                    break
                got_chunk = True
                text = _extract_visible_chunk_text(chunk)
                if text:
                    yield text
                p_tok, c_tok = _usage_counts(chunk)
                if p_tok or c_tok:
                    last_p, last_c = p_tok, c_tok
                finish = _chunk_finish_reason(chunk)
                if finish:
                    last_finish = finish
        if last_p or last_c:
            set_last_stream_usage(last_p, last_c)
        if last_finish and last_finish not in ("STOP", "FinishReason.STOP", ""):
            logger.warning("[GEMINI STREAM] finish_reason=%s model=%s", last_finish, model_id)
    except Exception as e:
        logger.error(f"[GEMINI STREAM] {type(e).__name__}: {e}")
        yield f"\n[Stream Error: {e}]"
