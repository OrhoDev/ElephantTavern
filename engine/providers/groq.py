import logging
import re
import requests
from typing import Optional
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type, retry_if_result

from engine.hard_rules import REF_VALIDATE_SYSTEM, compose_validate_prompt
from engine.keys import get_key

logger = logging.getLogger(__name__)

TEMPERATURE = 0.4

# Groq's per-minute token bucket refills in well under a second, so a burst of
# parallel stages (referee + intent + analyst) can trip 429 and recover almost
# immediately. Waiting the advertised window beats dropping the call.
MAX_RATE_LIMIT_WAIT = 30.0

_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", re.IGNORECASE)
_DURATION_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def _is_gpt_oss_model(model_id: str) -> bool:
    m = str(model_id or "").strip().lower()
    return m.startswith("openai/gpt-oss") or "/gpt-oss-" in m


def _visible_completion_text(payload: Optional[dict]) -> str:
    """User-visible text from a Groq message or stream delta.

    Narration and other prose paths take ``content`` only. ``reasoning`` and
    ``reasoning_content`` stay off that string; empty content yields nothing.
    """
    if not isinstance(payload, dict):
        return ""
    content = payload.get("content")
    if content is None:
        return ""
    text = str(content)
    if not text.strip():
        return ""
    return text


def _message_text_from_choice(message: Optional[dict]) -> str:
    """Sync completion text. Same rule as stream deltas: content, or nothing."""
    return _visible_completion_text(message)


def _completion_cap(max_tokens, default: int = 1024) -> int:
    """A missing or non-positive cap means the provider default.

    Assignments store ``0`` for "no explicit cap". Groq rejects that as
    ``max_tokens must be positive``.
    """
    try:
        cap = int(default if max_tokens is None else max_tokens)
    except (TypeError, ValueError):
        cap = int(default)
    return cap if cap > 0 else int(default)


def _apply_gpt_oss_options(payload: dict, model_id: str, **kwargs) -> None:
    """Keep answer tokens in ``content`` — gpt-oss otherwise burns the budget on reasoning."""
    if not _is_gpt_oss_model(model_id):
        return
    # Mutually exclusive with reasoning_format; keep content deltas non-empty for streaming.
    payload["include_reasoning"] = False
    effort = kwargs.get("reasoning_effort")
    if effort is None:
        effort = payload.get("reasoning_effort")
    if effort is None:
        effort = "low"
    payload["reasoning_effort"] = str(effort).strip().lower() or "low"
    # Short utility calls (classifier/referee) need headroom: gpt-oss still spends
    # completion tokens on internal reasoning even when include_reasoning is false.
    try:
        mt = int(payload.get("max_tokens") or 0)
    except (TypeError, ValueError):
        mt = 0
    if 0 < mt < 256:
        payload["max_tokens"] = 256


def _parse_duration(text):
    """Parse Groq reset windows such as '1ms', '370ms', '6s', '1m30s'."""
    if not text:
        return None
    matches = _DURATION_RE.findall(str(text))
    if not matches:
        try:
            return float(text)
        except (TypeError, ValueError):
            return None
    return sum(float(amount) * _DURATION_UNITS[unit.lower()] for amount, unit in matches)


_TRY_AGAIN_RE = re.compile(r"try again in ([0-9hms.\s]+)", re.IGNORECASE)


def rate_limit_delay(response):
    """Seconds to wait before retrying a 429.

    Prefers the window the API states outright, because a daily-quota 429 leaves
    the per-minute headers reading full and would otherwise look instantly
    retriable.
    """
    if response is None:
        return None
    headers = response.headers
    explicit = _parse_duration(headers.get("retry-after"))
    if explicit is not None:
        return explicit
    stated = _TRY_AGAIN_RE.search(_rate_limit_message(response))
    if stated:
        parsed = _parse_duration(stated.group(1))
        if parsed is not None:
            return parsed
    windows = [
        _parse_duration(headers.get("x-ratelimit-reset-tokens")),
        _parse_duration(headers.get("x-ratelimit-reset-requests")),
    ]
    windows = [w for w in windows if w is not None]
    return max(windows) if windows else None


def _rate_limit_message(response):
    """Groq's own explanation. Distinguishes an oversized request from a throttle."""
    try:
        body = response.json()
    except Exception:
        return ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or "").strip()
        if err:
            return str(err).strip()
    return ""


def _rate_limit_detail(response):
    """Which quota is exhausted, so a 429 is not misread as a 1ms hiccup."""
    headers = getattr(response, "headers", {}) or {}
    parts = []
    for kind in ("tokens", "requests"):
        remaining = headers.get(f"x-ratelimit-remaining-{kind}")
        limit = headers.get(f"x-ratelimit-limit-{kind}")
        reset = headers.get(f"x-ratelimit-reset-{kind}")
        if remaining is None and limit is None:
            continue
        parts.append(f"{kind}: {remaining}/{limit} left, resets in {reset}")
    detail = "; ".join(parts) if parts else "no rate-limit headers returned"
    message = _rate_limit_message(response)
    return f"{message} [{detail}]" if message else detail


def is_oversized_request(response):
    """Groq answers 429 for a prompt bigger than the whole per-minute allowance.

    The buckets still read full because nothing was consumed, so this looks like
    a throttle but never clears. Only a smaller prompt fixes it.
    """
    if getattr(response, "status_code", None) != 429:
        return False
    return "request too large" in _rate_limit_message(response).lower()


def _is_retriable_response(response):
    """Retry transient upstream failures and throttling that clears on its own."""
    if response is None:
        return False
    if response.status_code == 429:
        if is_oversized_request(response):
            return False
        # Only worth retrying if the quota actually refills soon.
        delay = rate_limit_delay(response)
        return delay is not None and delay <= MAX_RATE_LIMIT_WAIT
    return response.status_code in [502, 503, 504]


def _wait_before_retry(retry_state):
    """Honour the server's advertised reset window; back off otherwise."""
    outcome = retry_state.outcome
    if outcome is not None and not outcome.failed:
        response = outcome.result()
        if getattr(response, "status_code", None) == 429:
            delay = rate_limit_delay(response)
            if delay is not None:
                # Small cushion so we land after the bucket has actually refilled.
                return min(delay + 0.25, MAX_RATE_LIMIT_WAIT)
    return wait_exponential(multiplier=1, min=2, max=10)(retry_state)


@retry(
    stop=stop_after_attempt(4),
    wait=_wait_before_retry,
    retry=(retry_if_exception_type(requests.exceptions.RequestException) | retry_if_result(_is_retriable_response)),
    reraise=True
)
def _do_ask_request(url, headers, payload):
    return requests.post(url, headers=headers, json=payload, timeout=30)

def ask(
    prompt,
    system="",
    few_shot=None,
    temperature=None,
    max_tokens=None,
    top_p=None,
    model=None,
    api_key=None,
    seed=None,
    frequency_penalty=None,
    presence_penalty=None,
    **kwargs,
):
    messages = [{"role": "system", "content": system}]

    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})

    messages.append({"role": "user", "content": prompt})

    temp = TEMPERATURE if temperature is None else float(temperature)
    mt = _completion_cap(max_tokens)
    key = (api_key or kwargs.get("api_key_override") or "").strip() or get_key("GROQ_API_KEY") or ""
    if not key:
        return "API Error: No GROQ_API_KEY configured.", 0, 0, ""

    model_id = (model or "").strip() or "openai/gpt-oss-20b"
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": temp,
        "max_tokens": mt,
    }
    _apply_gpt_oss_options(payload, model_id, **kwargs)
    if top_p is not None:
        try:
            payload["top_p"] = float(top_p)
        except (TypeError, ValueError):
            pass
    if seed is not None:
        try:
            payload["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    if frequency_penalty is not None:
        try:
            payload["frequency_penalty"] = float(frequency_penalty)
        except (TypeError, ValueError):
            pass
    if presence_penalty is not None:
        try:
            payload["presence_penalty"] = float(presence_penalty)
        except (TypeError, ValueError):
            pass

    from engine.provider_json_schema import apply_groq_schema, groq_json_schema_retry_payload, pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        apply_groq_schema(payload, schema, schema_name, strict=strict, model_id=model_id)

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    try:
        response = _do_ask_request(url, headers, payload)
        
        if response.status_code == 429:
            detail = _rate_limit_detail(response)
            logger.warning("[GROQ] RATE LIMIT. %s", detail)
            return f"ERROR: Rate Limit. {detail}", 0, 0, detail
            
        if response.status_code == 400 and schema:
            try:
                err_json = response.json()
                err_msg = str(err_json).lower()
            except Exception:
                err_msg = ""
            from engine.provider_json_schema import groq_error_is_schema_failure

            if groq_error_is_schema_failure(err_msg) and groq_json_schema_retry_payload(payload):
                response = _do_ask_request(url, headers, payload)

        if response.status_code != 200:
            response_json = response.json()
            logger.error("[GROQ] API ERROR (%s): %s", response.status_code, response_json)
            return f"API Error: {response_json}", 0, 0, ""

        response_json = response.json()
        if "choices" not in response_json:
            return "API Error: Malformed response from Groq", 0, 0, ""

        choice = response_json["choices"][0]
        message = choice.get("message") or {}
        content = _message_text_from_choice(message)
        usage = response_json.get("usage", {})
        from engine.prompt_prefix_cache import status_with_length_finish

        status = status_with_length_finish("", choice.get("finish_reason"))
        return content, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), status

    except requests.exceptions.RequestException as e:
        logger.error("[GROQ] Network/API Error: %s", e)
        return f"API Error: Network failure ({type(e).__name__})", 0, 0, ""
    except Exception as e:
        logger.exception("[GROQ] Unexpected error in ask()")
        return f"API Error: {e}", 0, 0, ""

async def ask_stream(
    prompt,
    system="",
    few_shot=None,
    temperature=None,
    max_tokens=None,
    top_p=None,
    model=None,
    api_key=None,
    seed=None,
    frequency_penalty=None,
    presence_penalty=None,
    **kwargs,
):
    import json
    import asyncio
    messages = [{"role": "system", "content": system}]

    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})

    messages.append({"role": "user", "content": prompt})

    temp = TEMPERATURE if temperature is None else float(temperature)
    mt = _completion_cap(max_tokens)
    key = (api_key or kwargs.get("api_key_override") or "").strip() or get_key("GROQ_API_KEY") or ""
    if not key:
        yield "API Error: No GROQ_API_KEY configured."
        return

    model_id = (model or "").strip() or "openai/gpt-oss-20b"
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": temp,
        "max_tokens": mt,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    _apply_gpt_oss_options(payload, model_id, **kwargs)
    if top_p is not None:
        try: payload["top_p"] = float(top_p)
        except (TypeError, ValueError): pass
    if seed is not None:
        try: payload["seed"] = int(seed)
        except (TypeError, ValueError): pass
    if frequency_penalty is not None:
        try: payload["frequency_penalty"] = float(frequency_penalty)
        except (TypeError, ValueError): pass
    if presence_penalty is not None:
        try: payload["presence_penalty"] = float(presence_penalty)
        except (TypeError, ValueError): pass

    from engine.provider_json_schema import apply_groq_schema, pop_json_schema_kwargs

    sync_kwargs = dict(kwargs)
    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        apply_groq_schema(payload, schema, schema_name, strict=strict, model_id=model_id)
        sync_kwargs["json_schema"] = schema
        sync_kwargs["json_schema_name"] = schema_name
        sync_kwargs["json_schema_strict"] = strict

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    try:
        # We run the blocking requests.post stream in a separate thread so we don't block the async event loop
        def _get_stream():
            return requests.post(url, headers=headers, json=payload, stream=True, timeout=30)
            
        response = await asyncio.to_thread(_get_stream)

        for _ in range(3):
            if response.status_code != 429:
                break
            delay = rate_limit_delay(response)
            if delay is None or delay > MAX_RATE_LIMIT_WAIT:
                break
            response.close()
            await asyncio.sleep(min(delay + 0.25, MAX_RATE_LIMIT_WAIT))
            response = await asyncio.to_thread(_get_stream)

        if response.status_code == 429:
            detail = _rate_limit_detail(response)
            logger.warning("[GROQ] RATE LIMIT. %s", detail)
            yield f"API Error: Rate Limit. {detail}"
            return

        if response.status_code == 400 and schema:
            from engine.provider_json_schema import (
                groq_error_is_schema_failure,
                groq_json_schema_retry_payload,
            )

            try:
                err_json = response.json()
                err_msg = str(err_json).lower()
            except Exception:
                err_msg = ""
            if groq_error_is_schema_failure(err_msg) and groq_json_schema_retry_payload(payload):
                response = await asyncio.to_thread(_get_stream)

        if response.status_code != 200:
            try: err = response.json()
            except Exception: err = response.text
            yield f"API Error: {err}"
            return
            
        from engine.llm_router import set_last_stream_usage

        last_p, last_c = 0, 0
        yielded = False
        from engine.providers.stream_lines import iter_lines_off_loop

        async for line in iter_lines_off_loop(lambda: response):
            if line:
                decoded = line.decode('utf-8')
                if decoded.startswith("data: "):
                    data_str = decoded[6:]
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        usage = data.get("usage") or {}
                        if usage:
                            last_p = int(usage.get("prompt_tokens") or last_p)
                            last_c = int(usage.get("completion_tokens") or last_c)
                        choices = data.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        chunk = _visible_completion_text(delta)
                        if chunk:
                            yielded = True
                            yield chunk
                    except json.JSONDecodeError:
                        pass
            await asyncio.sleep(0) # yield control to event loop
        if last_p or last_c:
            set_last_stream_usage(last_p, last_c)
        if not yielded:
            # gpt-oss / structured streams sometimes return 200 with empty content
            # deltas. Prefer a same-provider sync completion over falling through
            # to a slower secondary provider.
            try:
                response.close()
            except Exception:
                pass
            logger.warning("[GROQ] Empty stream for %s; retrying sync ask()", model_id)
            content, p_tok, c_tok, _status = ask(
                prompt,
                system=system,
                few_shot=few_shot,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                model=model_id,
                api_key=api_key,
                seed=seed,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                **sync_kwargs,
            )
            if content and not str(content).startswith("API Error:") and not str(content).startswith("ERROR:"):
                if p_tok or c_tok:
                    set_last_stream_usage(int(p_tok or 0), int(c_tok or 0))
                yield content
                return
            yield content or "API Error: empty stream response"
    except Exception as e:
        logger.exception("[GROQ] Unexpected error in ask_stream()")
        yield f"\n[Stream Error: {e}]"

def validate(
    response,
    world_rules,
    scene,
    technique_summary,
    player_character: str = "",
    hard_rules_block: str = "",
):
    prompt = compose_validate_prompt(
        response,
        world_rules,
        scene,
        technique_summary,
        player_character,
        hard_rules_block,
    )
    content, p, c, status = ask(
        prompt,
        system=REF_VALIDATE_SYSTEM,
        temperature=0.0,
        max_tokens=192,
    )
    return content, p, c, status, prompt