"""
Anthropic provider - thin wrapper around the Anthropic Messages API.
Returns the same 4-tuple (content, prompt_tokens, completion_tokens, status)
as engine_groq and engine_local so all callers are uniform.

Prompt caching: when `enable_cache=True` (default for non-streaming calls),
the system prompt is sent as a content-block array with `cache_control` on the
final block. This instructs Anthropic's infrastructure to cache the system
prefix, reducing latency and billing on long sessions (~5-minute TTL).
Cache telemetry (cache_creation_tokens, cache_read_tokens) is logged at DEBUG
level and returned in the `status` string as JSON for the pipeline to parse.
"""

from __future__ import annotations

import json
import logging

from engine.keys import get_key

logger = logging.getLogger(__name__)

# The Messages API requires max_tokens. 0 from routing means no product cap.
_UNCAPPED_MAX_TOKENS = 32000


def _required_max_tokens(max_tokens: int) -> int:
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        cap = 0
    return cap if cap > 0 else _UNCAPPED_MAX_TOKENS


def _stream_event_type(event) -> str:
    if isinstance(event, dict):
        return str(event.get("type") or "")
    return str(getattr(event, "type", None) or "")


def _stream_delta_piece(event) -> str:
    """Extract incremental text or tool input_json from a content_block_delta event."""
    if _stream_event_type(event) != "content_block_delta":
        return ""
    delta = event.get("delta") if isinstance(event, dict) else getattr(event, "delta", None)
    if delta is None:
        return ""
    delta_type = delta.get("type") if isinstance(delta, dict) else getattr(delta, "type", None)
    if delta_type == "input_json_delta":
        if isinstance(delta, dict):
            return str(delta.get("partial_json") or "")
        return str(getattr(delta, "partial_json", None) or "")
    if delta_type == "text_delta":
        if isinstance(delta, dict):
            return str(delta.get("text") or "")
        return str(getattr(delta, "text", None) or "")
    return ""


def _build_system_blocks(system: str) -> list[dict]:
    """Wrap the system string as a single cacheable content block."""
    if not system:
        return []
    return [
        {
            "type": "text",
            "text": system,
            "cache_control": {"type": "ephemeral"},
        }
    ]


def _build_user_content(
    prompt: str,
    *,
    prompt_stable: str | None = None,
    prompt_volatile: str | None = None,
    enable_cache: bool = True,
):
    from engine.prompt_prefix_cache import combine_prompt_parts, should_use_prefix_cache

    if (
        prompt_stable is not None
        and prompt_volatile is not None
        and should_use_prefix_cache(
            enabled=enable_cache,
            stable=str(prompt_stable),
            volatile=str(prompt_volatile),
            few_shot=None,
        )
    ):
        blocks: list[dict] = []
        stable = str(prompt_stable)
        volatile = str(prompt_volatile)
        if stable.strip():
            blocks.append(
                {
                    "type": "text",
                    "text": stable,
                    "cache_control": {"type": "ephemeral"},
                }
            )
        if volatile.strip():
            blocks.append({"type": "text", "text": volatile})
        if blocks:
            return blocks
    if prompt_stable is not None and prompt_volatile is not None:
        return combine_prompt_parts(str(prompt_stable), str(prompt_volatile))
    return prompt


def ask(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float = 0.5,
    max_tokens: int = 1024,
    model: str = "claude-haiku-4-5-20251001",
    api_key: str = "",
    enable_cache: bool = True,
    **kwargs,
) -> tuple[str, int, int, str]:
    """
    Call the Anthropic Messages API synchronously.
    Returns (content, prompt_tokens, completion_tokens, status).
    `status` carries JSON cache telemetry when caching is active.
    """
    key = (api_key or "").strip() or get_key("ANTHROPIC_API_KEY") or ""
    if not key:
        return "API Error: No ANTHROPIC_API_KEY configured.", 0, 0, ""

    try:
        import anthropic as _anthropic
    except ImportError:
        return (
            "API Error: 'anthropic' package not installed. Run: pip install anthropic",
            0, 0, "",
        )

    client = _anthropic.Anthropic(api_key=key)

    messages: list[dict] = []
    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)
    user_content = _build_user_content(
        prompt,
        prompt_stable=prompt_stable,
        prompt_volatile=prompt_volatile,
        enable_cache=enable_cache and bool(enable_prefix_cache),
    )
    messages.append({"role": "user", "content": user_content})

    # Build system payload - use cached content blocks when supported.
    system_payload: str | list[dict]
    if enable_cache and system:
        system_payload = _build_system_blocks(system)
    else:
        system_payload = system or ""

    from engine.provider_json_schema import extract_anthropic_tool_json, pop_json_schema_kwargs

    schema, schema_name, _strict = pop_json_schema_kwargs(kwargs)
    create_kw: dict = {
        "model": model,
        "max_tokens": _required_max_tokens(max_tokens),
        "temperature": float(temperature),
        "system": system_payload,
        "messages": messages,
    }
    if schema:
        create_kw["tools"] = [
            {
                "name": schema_name,
                "description": "Structured extraction output.",
                "input_schema": schema,
            }
        ]
        create_kw["tool_choice"] = {"type": "tool", "name": schema_name}

    try:
        response = client.messages.create(**create_kw)
        if schema:
            content = extract_anthropic_tool_json(response)
        else:
            content = response.content[0].text if response.content else ""
        usage = response.usage
        p_tok = getattr(usage, "input_tokens", 0) or 0
        c_tok = getattr(usage, "output_tokens", 0) or 0
        cache_creation = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        telemetry = {
            "cache_creation_tokens": cache_creation,
            "cache_read_tokens": cache_read,
        }
        logger.debug(
            f"[ANTHROPIC] {model} → {p_tok}P / {c_tok}C "
            f"| cache_creation={cache_creation} cache_read={cache_read}"
        )
        return content, p_tok, c_tok, json.dumps(telemetry)
    except Exception as e:
        logger.error(f"[ANTHROPIC] {type(e).__name__}: {e}")
        return f"API Error: {e}", 0, 0, ""


async def ask_stream(
    prompt: str,
    system: str = "",
    few_shot=None,
    temperature: float = 0.5,
    max_tokens: int = 1024,
    model: str = "claude-3-5-haiku-latest",
    api_key: str = "",
    enable_cache: bool = True,
    **kwargs,
):
    key = (api_key or "").strip() or get_key("ANTHROPIC_API_KEY") or ""
    if not key:
        yield "API Error: No ANTHROPIC_API_KEY configured."
        return

    try:
        from anthropic import AsyncAnthropic
    except ImportError:
        yield "API Error: 'anthropic' package not installed."
        return

    client = AsyncAnthropic(api_key=key)

    messages: list[dict] = []
    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})
    prompt_stable = kwargs.pop("prompt_stable", None)
    prompt_volatile = kwargs.pop("prompt_volatile", None)
    enable_prefix_cache = kwargs.pop("enable_prefix_cache", True)
    user_content = _build_user_content(
        prompt,
        prompt_stable=prompt_stable,
        prompt_volatile=prompt_volatile,
        enable_cache=enable_cache and bool(enable_prefix_cache),
    )
    messages.append({"role": "user", "content": user_content})

    system_payload: str | list[dict]
    if enable_cache and system:
        system_payload = _build_system_blocks(system)
    else:
        system_payload = system or ""

    from engine.provider_json_schema import extract_anthropic_tool_json, pop_json_schema_kwargs

    schema, schema_name, _strict = pop_json_schema_kwargs(kwargs)
    stream_kw: dict = {
        "model": model,
        "max_tokens": _required_max_tokens(max_tokens),
        "temperature": float(temperature),
        "system": system_payload,
        "messages": messages,
    }
    if schema:
        stream_kw["tools"] = [
            {
                "name": schema_name,
                "description": "Structured extraction output.",
                "input_schema": schema,
            }
        ]
        stream_kw["tool_choice"] = {"type": "tool", "name": schema_name}

    try:
        async with client.messages.stream(**stream_kw) as stream:
            tool_json_chars = 0
            if schema:
                async for event in stream:
                    piece = _stream_delta_piece(event)
                    if not piece:
                        continue
                    tool_json_chars += len(piece)
                    yield piece
            else:
                async for text in stream.text_stream:
                    if text:
                        yield text
            try:
                final_msg = await stream.get_final_message()
                if schema and tool_json_chars == 0:
                    tool_json = extract_anthropic_tool_json(final_msg)
                    if tool_json:
                        yield tool_json
                usage = final_msg.usage
                cache_creation = getattr(usage, "cache_creation_input_tokens", 0) or 0
                cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
                if cache_creation or cache_read:
                    logger.debug(
                        f"[ANTHROPIC STREAM] {model} cache_creation={cache_creation} cache_read={cache_read}"
                    )
            except Exception:
                pass
    except Exception as e:
        logger.error(f"[ANTHROPIC STREAM] {type(e).__name__}: {e}")
        yield f"\n[Stream Error: {e}]"
