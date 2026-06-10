"""
Google AI Studio (Gemini) provider - thin wrapper around the unified google-genai SDK.
Returns the same 4-tuple (content, prompt_tokens, completion_tokens, status)
as other engine modules so all callers are uniform.
"""

from __future__ import annotations

import asyncio
import logging

from engine.keys import get_key

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash"
TEMPERATURE = 0.5


def _safety_settings():
    from google.genai import types

    return [
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
    ]


def _build_contents(prompt: str, few_shot=None) -> list:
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


def _build_config(system: str, temperature: float, max_tokens: int, top_p=None, **kwargs):
    from google.genai import types
    from engine.structured_output import pop_json_schema_kwargs, strip_additional_properties

    config_kw: dict = {
        "temperature": float(temperature),
        "max_output_tokens": int(max_tokens),
        "safety_settings": _safety_settings(),
    }
    if system:
        config_kw["system_instruction"] = system
    if top_p is not None:
        try:
            config_kw["top_p"] = float(top_p)
        except (TypeError, ValueError):
            pass
    schema, _schema_name, _strict = pop_json_schema_kwargs(kwargs)
    if schema:
        config_kw["response_mime_type"] = "application/json"
        config_kw["response_schema"] = strip_additional_properties(schema)
    return types.GenerateContentConfig(**config_kw)


def _usage_counts(response) -> tuple[int, int]:
    usage = getattr(response, "usage_metadata", None)
    if not usage:
        return 0, 0
    p_tok = getattr(usage, "prompt_token_count", 0) or 0
    c_tok = getattr(usage, "candidates_token_count", 0) or 0
    return int(p_tok), int(c_tok)


def _client(api_key: str = ""):
    from google import genai

    key = (api_key or "").strip() or get_key("GEMINI_API_KEY") or ""
    if not key:
        return None, "API Error: No GEMINI_API_KEY configured."
    return genai.Client(api_key=key), ""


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
    client, err = _client(api_key)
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
    config = _build_config(system, temp, mt, top_p=top_p, **kwargs)
    contents = _build_contents(prompt, few_shot)

    try:
        response = client.models.generate_content(
            model=model_id,
            contents=contents,
            config=config,
        )
        content = (response.text or "").strip()
        if not content:
            block_reason = getattr(response, "prompt_feedback", None)
            if block_reason:
                return f"API Error: Content blocked ({block_reason})", 0, 0, ""
            return "API Error: Empty response from Gemini", 0, 0, ""
        p_tok, c_tok = _usage_counts(response)
        logger.debug(f"[GEMINI] {model_id} → {p_tok}P / {c_tok}C")
        return content, p_tok, c_tok, ""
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
    config = _build_config(system, temp, mt, top_p=top_p, **kwargs)
    contents = _build_contents(prompt, few_shot)

    try:
        stream = client.models.generate_content_stream(
            model=model_id,
            contents=contents,
            config=config,
        )
        for chunk in stream:
            text = getattr(chunk, "text", None) or ""
            if text:
                yield text
            await asyncio.sleep(0)
    except Exception as e:
        logger.error(f"[GEMINI STREAM] {type(e).__name__}: {e}")
        yield f"\n[Stream Error: {e}]"
