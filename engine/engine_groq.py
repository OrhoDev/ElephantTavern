import re
import requests
import time
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type, retry_if_result

from engine.hard_rules import REF_VALIDATE_SYSTEM, compose_validate_prompt
from engine.keys import get_key

TEMPERATURE = 0.4

# Groq's per-minute token bucket refills in well under a second, so a burst of
# parallel stages (referee + intent + analyst) can trip 429 and recover almost
# immediately. Waiting the advertised window beats dropping the call.
MAX_RATE_LIMIT_WAIT = 30.0

_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", re.IGNORECASE)
_DURATION_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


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
    mt = 1024 if max_tokens is None else int(max_tokens)
    key = (api_key or kwargs.get("api_key_override") or "").strip() or get_key("GROQ_API_KEY") or ""
    if not key:
        return "API Error: No GROQ_API_KEY configured.", 0, 0, ""

    model_id = (model or "").strip() or "llama-3.3-70b-versatile"
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": temp,
        "max_tokens": mt,
    }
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

    from engine.structured_output import apply_groq_schema, groq_json_schema_retry_payload, pop_json_schema_kwargs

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
            print(f"\n[GROQ] [WARN] RATE LIMIT. {detail}")
            return f"ERROR: Rate Limit. {detail}", 0, 0, detail
            
        if response.status_code == 400 and schema:
            try:
                err_json = response.json()
                err_msg = str(err_json).lower()
            except Exception:
                err_msg = ""
            if "json_schema" in err_msg and groq_json_schema_retry_payload(payload):
                response = _do_ask_request(url, headers, payload)

        if response.status_code != 200:
            response_json = response.json()
            print(f"[GROQ] [ERROR] API ERROR ({response.status_code}): {response_json}")
            return f"API Error: {response_json}", 0, 0, ""

        response_json = response.json()
        if "choices" not in response_json:
            return "API Error: Malformed response from Groq", 0, 0, ""

        # Successful request
        print(f"[GROQ] [SUCCESS] Success. Remaining Tokens: {response.headers.get('x-ratelimit-remaining-tokens', 'N/A')}")
        
        content = response_json["choices"][0]["message"]["content"]
        usage = response_json.get("usage", {})
        
        return content, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), ""

    except requests.exceptions.RequestException as e:
        print(f"[GROQ] [ERROR] All retry attempts failed. Network/API Error: {e}")
        return f"API Error: Network failure ({type(e).__name__})", 0, 0, ""
    except Exception as e:
        print(f"[GROQ] [CRITICAL] Unexpected error in ask(): {e}")
        return f"System Error: {str(e)}", 0, 0, ""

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
    mt = 1024 if max_tokens is None else int(max_tokens)
    key = (api_key or kwargs.get("api_key_override") or "").strip() or get_key("GROQ_API_KEY") or ""
    if not key:
        yield "API Error: No GROQ_API_KEY configured."
        return

    model_id = (model or "").strip() or "llama-3.3-70b-versatile"
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": temp,
        "max_tokens": mt,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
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

    from engine.structured_output import apply_groq_schema, pop_json_schema_kwargs

    schema, schema_name, strict = pop_json_schema_kwargs(kwargs)
    if schema:
        apply_groq_schema(payload, schema, schema_name, strict=strict, model_id=model_id)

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
            print(f"\n[GROQ] [WARN] RATE LIMIT. {detail}")
            yield f"API Error: Rate Limit. {detail}"
            return

        if response.status_code == 400 and schema:
            from engine.structured_output import groq_json_schema_retry_payload

            try:
                err_json = response.json()
                err_msg = str(err_json).lower()
            except Exception:
                err_msg = ""
            if "json_schema" in err_msg and groq_json_schema_retry_payload(payload):
                response = await asyncio.to_thread(_get_stream)

        if response.status_code != 200:
            try: err = response.json()
            except Exception: err = response.text
            yield f"API Error: {err}"
            return
            
        from engine.llm_router import set_last_stream_usage

        last_p, last_c = 0, 0
        for line in response.iter_lines():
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
                        chunk = delta.get("content") or ""
                        if chunk:
                            yield chunk
                    except json.JSONDecodeError:
                        pass
            await asyncio.sleep(0) # yield control to event loop
        if last_p or last_c:
            set_last_stream_usage(last_p, last_c)
    except Exception as e:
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