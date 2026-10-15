"""
OpenAI-compatible chat providers (Cerebras, SambaNova, OpenRouter, Mistral, GitHub Models, Cohere).
Returns the same 4-tuple as engine_groq / engine_openai.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator, Dict, List, Optional

import requests

from engine.keys import get_key
from engine.openai_compat_config import get_openai_compat_provider

logger = logging.getLogger(__name__)

TEMPERATURE = 0.5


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
    params.update(extra)


def _resolve_key(provider: str, api_key: str = "") -> tuple[Optional[object], str]:
    spec = get_openai_compat_provider(provider)
    if not spec:
        return None, f"API Error: Unknown OpenAI-compatible provider '{provider}'."
    key = (api_key or "").strip() or (get_key(spec.env_key) or "")
    if not key:
        return None, f"API Error: No {spec.env_key} configured."
    return spec, ""


def _build_messages(
    prompt: str,
    system: str,
    few_shot=None,
    *,
    prompt_stable: str | None = None,
    prompt_volatile: str | None = None,
    enable_prefix_cache: bool = True,
) -> List[Dict[str, str]]:
    from engine.prompt_prefix_cache import combine_prompt_parts

    user_text = str(prompt or "")
    if prompt_stable is not None and prompt_volatile is not None:
        user_text = combine_prompt_parts(str(prompt_stable), str(prompt_volatile))
    messages: List[Dict[str, str]] = [{"role": "system", "content": system or ""}]
    if few_shot:
        messages.append({"role": "user", "content": str(few_shot["input"])})
        messages.append({"role": "assistant", "content": str(few_shot["output"])})
    messages.append({"role": "user", "content": user_text})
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
        base_url=spec.base_url,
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
    model_id = (model or "").strip() or spec.default_model
    or_model_route = kwargs.pop("or_model_route", None)
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)
    params: dict = {
        "model": model_id,
        "messages": _build_messages(
            prompt,
            system,
            few_shot,
            prompt_stable=prompt_stable,
            prompt_volatile=prompt_volatile,
            enable_prefix_cache=enable_prefix_cache,
        ),
        "temperature": float(temperature),
        "max_tokens": int(max_tokens),
    }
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

    _apply_openrouter_route(
        params,
        provider=provider,
        model_id=model_id,
        or_model_route=or_model_route,
    )

    from engine.provider_json_schema import apply_openai_compatible_schema, pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        apply_openai_compatible_schema(params, schema, schema_name, strict=strict)

    try:
        client = _build_client(spec, key)
        response = client.chat.completions.create(**params)
        content = response.choices[0].message.content or ""
        usage = response.usage
        p_tok = getattr(usage, "prompt_tokens", 0) or 0
        c_tok = getattr(usage, "completion_tokens", 0) or 0
        from engine.prompt_prefix_cache import openai_cache_status_json

        status = openai_cache_status_json(usage)
        logger.debug("[%s] %s → %sP / %sC", provider.upper(), model_id, p_tok, c_tok)
        return content, p_tok, c_tok, status
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        blob = str(exc).lower()
        if status in (402, 429) or "payment_required" in blob or "rate limit" in blob:
            logger.warning("[%s] %s: %s", provider.upper(), type(exc).__name__, exc)
        else:
            logger.error("[%s] %s: %s", provider.upper(), type(exc).__name__, exc)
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
    model_id = (model or "").strip() or spec.default_model
    or_model_route = kwargs.pop("or_model_route", None)
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)
    payload: dict = {
        "model": model_id,
        "messages": _build_messages(
            prompt,
            system,
            few_shot,
            prompt_stable=prompt_stable,
            prompt_volatile=prompt_volatile,
            enable_prefix_cache=enable_prefix_cache,
        ),
        "temperature": float(temperature),
        "max_tokens": int(max_tokens),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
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

    _apply_openrouter_route(
        payload,
        provider=provider,
        model_id=model_id,
        or_model_route=or_model_route,
    )

    # The router picks the incremental JSON path based on this provider's declared
    # structured-output tier, so the schema has to reach the request here too.
    from engine.provider_json_schema import apply_openai_compatible_schema, pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        apply_openai_compatible_schema(payload, schema, schema_name, strict=strict)

    url = spec.base_url.rstrip("/") + "/chat/completions"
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

        # Force UTF-8: OpenRouter SSE often omits charset; requests then defaults to
        # ISO-8859-1 and curly quotes become mojibake (â€™ / â€”) in the UI.
        response.encoding = "utf-8"
        prompt_tokens = 0
        completion_tokens = 0
        for raw_line in response.iter_lines():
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
            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = (choices[0].get("delta") or {}).get("content")
            if delta:
                yield delta
        set_last_stream_usage(prompt_tokens, completion_tokens)
    except Exception as exc:
        logger.error("[%s STREAM] %s: %s", provider.upper(), type(exc).__name__, exc)
        yield f"API Error: {exc}"
