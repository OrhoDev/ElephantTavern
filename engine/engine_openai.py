"""
OpenAI provider - thin wrapper around the OpenAI Chat Completions API.
Returns the same 4-tuple (content, prompt_tokens, completion_tokens, status)
as engine_groq and engine_local so all callers are uniform.
"""

from __future__ import annotations

import os
import logging
from engine.keys import get_key

logger = logging.getLogger(__name__)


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

    messages: list[dict] = [{"role": "system", "content": system or ""}]
    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})
    messages.append({"role": "user", "content": prompt})

    params: dict = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens),
    }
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

    try:
        response = client.chat.completions.create(**params)
        content = response.choices[0].message.content or ""
        usage = response.usage
        p_tok = getattr(usage, "prompt_tokens", 0) or 0
        c_tok = getattr(usage, "completion_tokens", 0) or 0
        logger.debug(f"[OPENAI] {model} → {p_tok}P / {c_tok}C")
        return content, p_tok, c_tok, ""
    except Exception as e:
        logger.error(f"[OPENAI] {type(e).__name__}: {e}")
        return f"API Error: {e}", 0, 0, ""
