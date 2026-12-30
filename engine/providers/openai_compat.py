"""
OpenAI-compatible chat providers (Cerebras, SambaNova, OpenRouter, Mistral, GitHub Models, Cohere, DeepSeek, Qwen).
Returns the same 4-tuple as engine_groq / engine_openai.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextvars import ContextVar
from typing import Any, AsyncIterator, Dict, List, Optional

import requests

from engine.keys import get_key
from engine.openai_compat_config import (
    get_openai_compat_provider,
    resolve_openai_compat_base_url,
    resolve_openai_compat_model,
)

logger = logging.getLogger(__name__)

# Set by a successful chat completion. The router copies it out before the
# next hop. Empty when the provider sent no scratchpad.
_pending_reasoning: ContextVar[str] = ContextVar("openai_compat_reasoning", default="")


def take_reasoning() -> str:
    """Return and clear the scratchpad from the latest completion in this context."""
    text = str(_pending_reasoning.get() or "")
    _pending_reasoning.set("")
    return text


def _message_reasoning(message: Any) -> str:
    """DeepSeek and similar compat models put the scratchpad beside content."""
    if message is None:
        return ""
    for attr in ("reasoning_content", "reasoning"):
        raw = getattr(message, attr, None)
        if isinstance(raw, str) and raw.strip():
            return raw
    extra = getattr(message, "model_extra", None)
    if isinstance(extra, dict):
        for key in ("reasoning_content", "reasoning"):
            raw = extra.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw
    return ""

TEMPERATURE = 0.5


def _stash_openrouter_repetition_penalty(params: dict) -> None:
    """Move OpenRouter ``repetition_penalty`` into ``extra_body``.

    The OpenAI SDK rejects that kwarg on ``chat.completions.create``. ``extra_body``
    is merged onto the JSON body, which is where OpenRouter reads the field.
    Raw HTTP streaming keeps the top-level key from ``_apply_provider_sampling_params``.
    """
    if "repetition_penalty" not in params:
        return
    extra = params.get("extra_body")
    if not isinstance(extra, dict):
        extra = {}
        params["extra_body"] = extra
    extra["repetition_penalty"] = params.pop("repetition_penalty")


def _apply_provider_sampling_params(
    params: dict,
    *,
    provider: str,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    repetition_penalty: float | None = None,
) -> None:
    """OpenRouter uses repetition_penalty; other OpenAI-compat hosts use frequency_penalty."""
    prov = str(provider or "").strip().lower()
    if prov == "openrouter":
        if repetition_penalty is not None:
            params["repetition_penalty"] = float(repetition_penalty)
        elif frequency_penalty is not None:
            params["repetition_penalty"] = float(frequency_penalty)
        if presence_penalty is not None:
            params["presence_penalty"] = float(presence_penalty)
        return
    if frequency_penalty is not None:
        params["frequency_penalty"] = float(frequency_penalty)
    if presence_penalty is not None:
        params["presence_penalty"] = float(presence_penalty)


def _apply_deepseek_thinking(params: dict, *, provider: str, kwargs: dict) -> None:
    """Narrator default: thinking off. Pass enable_thinking=True to opt in."""
    if str(provider or "").strip().lower() != "deepseek":
        return
    extra = params.get("extra_body")
    if not isinstance(extra, dict):
        extra = {}
        params["extra_body"] = extra
    if isinstance(extra.get("thinking"), dict):
        return
    thinking = kwargs.pop("thinking", None)
    enable = bool(kwargs.pop("enable_thinking", False))
    if thinking is None:
        thinking = {"type": "enabled" if enable else "disabled"}
    extra["thinking"] = thinking


# Below this a model that thinks first spends the whole budget and answers nothing.
_ROOM_TO_THINK_TOKENS = 1200


def _apply_openrouter_deepseek_thinking(params: dict, *, provider: str, off: bool = False) -> None:
    """Short jobs on a DeepSeek model through OpenRouter: thinking off. So is any job with ``off``.

    DeepSeek's own API already runs with it off. OpenRouter switches it on, and a
    220-token job then comes back empty. R1 cannot switch it off.
    """
    model = str(params.get("model") or "").strip().lower()
    if str(provider or "").strip().lower() != "openrouter" or not model.startswith("deepseek/"):
        return
    cap = int(params.get("max_tokens") or 0)
    if "-r1" in model or not (off or 0 < cap <= _ROOM_TO_THINK_TOKENS):
        return
    extra = params.setdefault("extra_body", {})
    if isinstance(extra, dict):
        extra.setdefault("reasoning", {"enabled": False})


def _apply_qwen_thinking(params: dict, *, provider: str, kwargs: dict) -> None:
    """DashScope compatible-mode: ``enable_thinking`` defaults off for narrator."""
    if str(provider or "").strip().lower() != "qwen":
        return
    extra = params.get("extra_body")
    if not isinstance(extra, dict):
        extra = {}
        params["extra_body"] = extra
    if "enable_thinking" in extra:
        kwargs.pop("enable_thinking", None)
        return
    extra["enable_thinking"] = bool(kwargs.pop("enable_thinking", False))


def normalize_openai_image_parts(images) -> List[Dict[str, Any]]:
    """OpenAI-compat ``image_url`` parts from URLs, data-URLs, or ``{url: ...}``."""
    parts: List[Dict[str, Any]] = []
    if not images:
        return parts
    raw_list = images if isinstance(images, (list, tuple)) else [images]
    for raw in raw_list:
        url = ""
        if isinstance(raw, str):
            url = raw.strip()
        elif isinstance(raw, dict):
            inner = raw.get("image_url")
            if isinstance(inner, dict):
                url = str(inner.get("url") or "").strip()
            elif isinstance(inner, str):
                url = inner.strip()
            if not url:
                url = str(raw.get("url") or "").strip()
        if url:
            parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts


def _merge_extra_body_into_http_payload(payload: dict) -> None:
    """SDK uses extra_body; raw HTTP PUT those fields on the JSON body."""
    extra = payload.pop("extra_body", None)
    if isinstance(extra, dict) and extra:
        for key, value in extra.items():
            payload.setdefault(key, value)


def _apply_openrouter_route(
    params: dict,
    *,
    provider: str,
    model_id: str,
    or_model_route: object = None,
) -> None:
    if str(provider or "").strip().lower() != "openrouter":
        return
    from engine.model_config import normalize_or_model_route, openrouter_models_payload

    route = normalize_or_model_route(
        or_model_route if or_model_route is not None else [],
        primary=model_id,
        provider=provider,
    )
    if not route and model_id:
        route = [model_id]
    extra = openrouter_models_payload(route)
    model = extra.get("model")
    if model:
        params["model"] = model
    # The OpenAI SDK rejects `models` as a create() kwarg. extra_body is merged
    # onto the JSON body, which is where OpenRouter reads the fallback list.
    # Raw HTTP streaming lifts extra_body back to the top level.
    models = extra.get("models")
    if isinstance(models, list) and len(models) > 1:
        body = params.get("extra_body")
        if not isinstance(body, dict):
            body = {}
            params["extra_body"] = body
        body["models"] = list(models)


def _resolve_key(provider: str, api_key: str = "") -> tuple[Optional[object], str]:
    spec = get_openai_compat_provider(provider)
    if not spec:
        return None, f"API Error: Unknown OpenAI-compatible provider '{provider}'."
    key = (api_key or "").strip() or (get_key(spec.env_key) or "")
    if not key:
        return None, f"API Error: No {spec.env_key} configured."
    return spec, ""


def _apply_compat_response_format(
    params: dict,
    provider: str,
    schema: dict,
    name: str,
    *,
    strict: bool,
) -> None:
    """JSON_OBJECT-tier hops (DeepSeek, Qwen, …) reject ``json_schema``."""
    from engine.llm_router.capabilities import StructuredOutputTier, resolve_tier
    from engine.provider_json_schema import (
        apply_openai_compatible_schema,
        describe_schema_in_messages,
        mark_schema_dropped,
    )

    model_id = str(params.get("model") or "")
    if resolve_tier(provider, model_id) == StructuredOutputTier.JSON_OBJECT:
        params["response_format"] = {"type": "json_object"}
        describe_schema_in_messages(params, schema)
        mark_schema_dropped()
        return
    apply_openai_compatible_schema(params, schema, name, strict=strict)


def _build_messages(
    prompt: str,
    system: str,
    few_shot=None,
    *,
    prompt_stable: str | None = None,
    prompt_volatile: str | None = None,
    enable_prefix_cache: bool = True,
    images=None,
) -> List[Dict[str, Any]]:
    """Stable text first, volatile last — DeepSeek/OpenAI prefix cache needs that order.

    DeepSeek does not take Anthropic ``cache_control``. Hits are implicit prefix
    units: keep the system string and the start of the user message byte-identical
    across hops, and never insert an empty system message.
    """
    from engine.prompt_prefix_cache import combine_prompt_parts, should_use_prefix_cache

    user_text = str(prompt or "")
    have_parts = prompt_stable is not None and prompt_volatile is not None
    if have_parts and should_use_prefix_cache(
        enabled=enable_prefix_cache,
        stable=str(prompt_stable),
        volatile=str(prompt_volatile),
        few_shot=few_shot,
    ):
        user_text = combine_prompt_parts(str(prompt_stable), str(prompt_volatile))
    elif have_parts:
        user_text = combine_prompt_parts(str(prompt_stable), str(prompt_volatile))
    messages: List[Dict[str, Any]] = []
    system_text = str(system or "")
    if system_text.strip():
        messages.append({"role": "system", "content": system_text})
    if few_shot:
        messages.append({"role": "user", "content": str(few_shot["input"])})
        messages.append({"role": "assistant", "content": str(few_shot["output"])})
    image_parts = normalize_openai_image_parts(images)
    if image_parts:
        user_content: Any = [{"type": "text", "text": user_text}, *image_parts]
    else:
        user_content = user_text
    messages.append({"role": "user", "content": user_content})
    return messages


def _build_client(spec, api_key: str):
    try:
        import openai as _openai
    except ImportError as exc:
        raise RuntimeError(
            "API Error: 'openai' package not installed. Run: pip install openai"
        ) from exc
    default_headers = dict(spec.extra_headers or {})
    return _openai.OpenAI(
        api_key=api_key,
        base_url=resolve_openai_compat_base_url(spec),
        default_headers=default_headers or None,
    )


def ask(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float = TEMPERATURE,
    max_tokens: int = 1024,
    model: str = "",
    api_key: str = "",
    *,
    provider: str,
    top_p: float | None = None,
    seed: int | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    **kwargs,
) -> tuple[str, int, int, str]:
    spec, err = _resolve_key(provider, api_key=api_key)
    if spec is None:
        return err, 0, 0, ""

    key = (api_key or "").strip() or (get_key(spec.env_key) or "")
    model_id = resolve_openai_compat_model(spec, model)
    or_model_route = kwargs.pop("or_model_route", None)
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)
    images = kwargs.pop("images", None)
    params: dict = {
        "model": model_id,
        "messages": _build_messages(
            prompt,
            system,
            few_shot,
            prompt_stable=prompt_stable,
            prompt_volatile=prompt_volatile,
            enable_prefix_cache=enable_prefix_cache,
            images=images,
        ),
        "temperature": float(temperature),
    }
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        cap = 0
    if cap > 0:
        params["max_tokens"] = cap
    if top_p is not None:
        params["top_p"] = float(top_p)
    if seed is not None:
        params["seed"] = int(seed)
    rep_pen = kwargs.pop("repetition_penalty", None)
    _apply_provider_sampling_params(
        params,
        provider=provider,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        repetition_penalty=rep_pen,
    )
    if str(provider or "").strip().lower() == "openrouter":
        _stash_openrouter_repetition_penalty(params)
    no_thinking = kwargs.get("enable_thinking") is False
    _apply_deepseek_thinking(params, provider=provider, kwargs=kwargs)
    _apply_openrouter_deepseek_thinking(params, provider=provider, off=no_thinking)
    _apply_qwen_thinking(params, provider=provider, kwargs=kwargs)

    _apply_openrouter_route(
        params,
        provider=provider,
        model_id=model_id,
        or_model_route=or_model_route,
    )

    from engine.provider_json_schema import pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        _apply_compat_response_format(
            params, provider, schema, schema_name, strict=strict
        )

    try:
        t0 = time.monotonic()
        client = _build_client(spec, key)
        response = client.chat.completions.create(**params)
        message = response.choices[0].message
        content = message.content or ""
        _pending_reasoning.set(_message_reasoning(message))
        usage = response.usage
        p_tok = getattr(usage, "prompt_tokens", 0) or 0
        c_tok = getattr(usage, "completion_tokens", 0) or 0
        from engine.prompt_prefix_cache import openai_cache_status_json

        from engine.prompt_prefix_cache import status_with_length_finish

        finish = getattr(response.choices[0], "finish_reason", None)
        status = status_with_length_finish(openai_cache_status_json(usage), finish)
        latency_ms = int((time.monotonic() - t0) * 1000)
        logger.debug(
            "[%s] %s → %sP / %sC %sms",
            provider.upper(),
            model_id,
            p_tok,
            c_tok,
            latency_ms,
        )
        return content, p_tok, c_tok, status
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        blob = str(exc).lower()
        if status in (402, 429) or "payment_required" in blob or "rate limit" in blob:
            logger.warning("[%s] %s: %s", provider.upper(), type(exc).__name__, exc)
        else:
            logger.error("[%s] %s: %s", provider.upper(), type(exc).__name__, exc)
        _pending_reasoning.set("")
        return f"API Error: {exc}", 0, 0, ""


async def ask_stream(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float = TEMPERATURE,
    max_tokens: int = 1024,
    model: str = "",
    api_key: str = "",
    *,
    provider: str,
    top_p: float | None = None,
    seed: int | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    **kwargs,
) -> AsyncIterator[str]:
    spec, err = _resolve_key(provider, api_key=api_key)
    if spec is None:
        yield err
        return

    key = (api_key or "").strip() or (get_key(spec.env_key) or "")
    model_id = resolve_openai_compat_model(spec, model)
    or_model_route = kwargs.pop("or_model_route", None)
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)
    images = kwargs.pop("images", None)
    payload: dict = {
        "model": model_id,
        "messages": _build_messages(
            prompt,
            system,
            few_shot,
            prompt_stable=prompt_stable,
            prompt_volatile=prompt_volatile,
            enable_prefix_cache=enable_prefix_cache,
            images=images,
        ),
        "temperature": float(temperature),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        cap = 0
    if cap > 0:
        payload["max_tokens"] = cap
    if top_p is not None:
        payload["top_p"] = float(top_p)
    if seed is not None:
        payload["seed"] = int(seed)
    rep_pen = kwargs.pop("repetition_penalty", None)
    _apply_provider_sampling_params(
        payload,
        provider=provider,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        repetition_penalty=rep_pen,
    )

    no_thinking = kwargs.get("enable_thinking") is False
    _apply_deepseek_thinking(payload, provider=provider, kwargs=kwargs)
    _apply_openrouter_deepseek_thinking(payload, provider=provider, off=no_thinking)
    _apply_qwen_thinking(payload, provider=provider, kwargs=kwargs)
    _apply_openrouter_route(
        payload,
        provider=provider,
        model_id=model_id,
        or_model_route=or_model_route,
    )
    _merge_extra_body_into_http_payload(payload)

    # The router picks the incremental JSON path based on this provider's declared
    # structured-output tier, so the schema has to reach the request here too.
    from engine.provider_json_schema import pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        _apply_compat_response_format(
            payload, provider, schema, schema_name, strict=strict
        )

    url = resolve_openai_compat_base_url(spec) + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        **dict(spec.extra_headers or {}),
    }

    def _post_stream():
        return requests.post(url, headers=headers, json=payload, stream=True, timeout=60)

    try:
        response = await asyncio.to_thread(_post_stream)
        if response.status_code == 429:
            retry_after = str(response.headers.get("Retry-After") or "").strip()
            detail = "Rate Limit"
            if retry_after:
                detail += f". Retry after {retry_after}s"
            yield f"API Error: {detail}"
            return
        if response.status_code != 200:
            try:
                detail = response.json()
            except Exception:
                detail = response.text[:200]
            yield f"API Error: {detail}"
            return

        from engine.llm_router import set_last_stream_usage
        from engine.prompt_prefix_cache import openai_usage_cache_fields

        # Force UTF-8: OpenRouter SSE often omits charset; requests then defaults to
        # ISO-8859-1 and curly quotes become mojibake (â€™ / â€”) in the UI.
        response.encoding = "utf-8"
        prompt_tokens = 0
        completion_tokens = 0
        cache_fields: dict = {}
        from engine.providers.stream_lines import iter_lines_off_loop

        async for raw_line in iter_lines_off_loop(lambda: response):
            if not raw_line:
                continue
            try:
                line = raw_line.decode("utf-8")
            except UnicodeDecodeError:
                line = raw_line.decode("utf-8", errors="replace")
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            usage = chunk.get("usage") or {}
            if usage:
                prompt_tokens = int(usage.get("prompt_tokens") or prompt_tokens)
                completion_tokens = int(usage.get("completion_tokens") or completion_tokens)
                fields = openai_usage_cache_fields(usage)
                if fields:
                    cache_fields.update(fields)
            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = (choices[0].get("delta") or {}).get("content")
            if delta:
                yield delta
        set_last_stream_usage(prompt_tokens, completion_tokens, cache_fields)
    except Exception as exc:
        logger.error("[%s STREAM] %s: %s", provider.upper(), type(exc).__name__, exc)
        yield f"API Error: {exc}"
