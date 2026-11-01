"""
OpenAI provider - thin wrapper around the OpenAI Chat Completions API.
Returns the same 4-tuple (content, prompt_tokens, completion_tokens, status)
as engine_groq and engine_local so all callers are uniform.
"""

from __future__ import annotations

import os
import logging
from typing import AsyncIterator

from engine.keys import get_key

logger = logging.getLogger(__name__)


def _build_params(
    prompt: str,
    system: str,
    few_shot,
    temperature: float,
    max_tokens: int,
    model: str,
    top_p: float | None,
    seed: int | None,
    frequency_penalty: float | None,
    presence_penalty: float | None,
    kwargs: dict,
) -> dict:
    from engine.prompt_prefix_cache import combine_prompt_parts

    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    kwargs.pop("enable_prefix_cache", None)
    user_text = str(prompt or "")
    if prompt_stable is not None and prompt_volatile is not None:
        user_text = combine_prompt_parts(str(prompt_stable), str(prompt_volatile))

    messages: list[dict] = [{"role": "system", "content": system or ""}]
    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})
    messages.append({"role": "user", "content": user_text})

    params: dict = {
        "model": model,
        "messages": messages,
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
    if frequency_penalty is not None:
        params["frequency_penalty"] = float(frequency_penalty)
    if presence_penalty is not None:
        params["presence_penalty"] = float(presence_penalty)

    from engine.provider_json_schema import apply_openai_compatible_schema, pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        apply_openai_compatible_schema(params, schema, schema_name, strict=strict)
    return params


def ask(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float = 0.5,
    max_tokens: int = 1024,
    model: str = "gpt-4o",
    api_key: str = "",
    top_p: float | None = None,
    seed: int | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    **kwargs,
) -> tuple[str, int, int, str]:
    """
    Call the OpenAI Chat Completions API synchronously.
    Returns (content, prompt_tokens, completion_tokens, status).
    """
    key = (api_key or "").strip() or get_key("OPENAI_API_KEY") or ""
    if not key:
        return "API Error: No OPENAI_API_KEY configured.", 0, 0, ""

    try:
        import openai as _openai
    except ImportError:
        return (
            "API Error: 'openai' package not installed. Run: pip install openai",
            0, 0, "",
        )

    client = _openai.OpenAI(api_key=key)
    params = _build_params(
        prompt, system, few_shot, temperature, max_tokens, model,
        top_p, seed, frequency_penalty, presence_penalty, kwargs,
    )

    try:
        response = client.chat.completions.create(**params)
        content = response.choices[0].message.content or ""
        usage = response.usage
        p_tok = getattr(usage, "prompt_tokens", 0) or 0
        c_tok = getattr(usage, "completion_tokens", 0) or 0
        from engine.prompt_prefix_cache import openai_cache_status_json

        status = openai_cache_status_json(usage)
        logger.debug(f"[OPENAI] {model} → {p_tok}P / {c_tok}C")
        return content, p_tok, c_tok, status
    except Exception as e:
        logger.error(f"[OPENAI] {type(e).__name__}: {e}")
        return f"API Error: {e}", 0, 0, ""


async def ask_stream(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float = 0.5,
    max_tokens: int = 1024,
    model: str = "gpt-4o",
    api_key: str = "",
    top_p: float | None = None,
    seed: int | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    **kwargs,
) -> AsyncIterator[str]:
    key = (api_key or "").strip() or get_key("OPENAI_API_KEY") or ""
    if not key:
        yield "API Error: No OPENAI_API_KEY configured."
        return

    try:
        import openai as _openai
    except ImportError:
        yield "API Error: 'openai' package not installed. Run: pip install openai"
        return

    client = _openai.AsyncOpenAI(api_key=key)
    params = _build_params(
        prompt, system, few_shot, temperature, max_tokens, model,
        top_p, seed, frequency_penalty, presence_penalty, kwargs,
    )
    params["stream"] = True
    params["stream_options"] = {"include_usage": True}

    try:
        from engine.llm_router import set_last_stream_usage

        stream = await client.chat.completions.create(**params)
        p_tok, c_tok = 0, 0
        async for chunk in stream:
            usage = getattr(chunk, "usage", None)
            if usage:
                p_tok = getattr(usage, "prompt_tokens", 0) or p_tok
                c_tok = getattr(usage, "completion_tokens", 0) or c_tok
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0].delta, "content", None)
            if delta:
                yield delta
        set_last_stream_usage(p_tok, c_tok)
        logger.debug(f"[OPENAI STREAM] {model} → {p_tok}P / {c_tok}C")
    except Exception as e:
        logger.error(f"[OPENAI STREAM] {type(e).__name__}: {e}")
        yield f"API Error: {e}"
