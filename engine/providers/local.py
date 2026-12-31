import json
import logging

import httpx
import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from engine.hard_rules import REF_VALIDATE_SYSTEM, compose_validate_prompt
from engine.keys import ollama_url
from engine.local_pace import TOO_SLOW, request_timeout

_log = logging.getLogger(__name__)

TEMPERATURE = 0.30
TOP_K = 40
_OLLAMA_STATUS = None


def _ollama_options(prompt, system, temperature, max_tokens, kwargs):
    from engine.model_context import ollama_num_ctx

    temp = TEMPERATURE if temperature is None else float(temperature)
    model = str(kwargs.get("model") or "").strip() or "llama3.1:8b"
    options = {
        "num_ctx": ollama_num_ctx(
            model, prompt=prompt or "", system=system or "", max_tokens=max_tokens
        ),
        "temperature": temp,
        "top_k": TOP_K,
        "repeat_penalty": 1.1,
    }
    try:
        predict = int(max_tokens) if max_tokens is not None else None
    except (TypeError, ValueError):
        predict = None
    if predict is not None:
        # Ollama treats -1 as no completion cap. 0 from routing means the same.
        options["num_predict"] = predict if predict > 0 else -1
    seed = kwargs.get("seed")
    if seed is not None:
        try:
            options["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    top_p = kwargs.get("top_p")
    if top_p is not None:
        try:
            options["top_p"] = float(top_p)
        except (TypeError, ValueError):
            pass
    return model, options

def _generate_url(base_url: str = "") -> str:
    root = str(base_url or "").strip().rstrip("/")
    if root:
        return root + "/api/generate"
    return ollama_url("/api/generate")


@retry(
    stop=stop_after_attempt(2), # Local model retries once (total 2 attempts) to handle cold starts
    wait=wait_exponential(multiplier=1, min=1, max=5),
    # Not after a silence: the same question again would take as long again.
    retry=retry_if_exception_type(requests.exceptions.ConnectionError),
    reraise=True
)
def _do_ollama_request(json_payload, base_url: str = "", seconds=None):
    return requests.post(
        _generate_url(base_url),
        json=json_payload,
        timeout=request_timeout(seconds),
    )


def _unavailable(exc: Exception) -> str:
    if isinstance(exc, (requests.exceptions.ReadTimeout, httpx.ReadTimeout)):
        return f"API Error: {TOO_SLOW}"
    return f"API Error: Local engine unavailable ({type(exc).__name__})"


def ask(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs):
    global _OLLAMA_STATUS
    if few_shot:
        system += f"\n\nExample Output Pattern:\n{few_shot['output']}"
        prompt = f"Example Action:\n{few_shot['input']}\n\nNow process this action:\n{prompt}"

    model, options = _ollama_options(prompt, system, temperature, max_tokens, kwargs)
    payload = {
        "prompt": prompt,
        "model": model,
        "system": system,
        "stream": False,
        "options": options,
    }

    from engine.provider_json_schema import ollama_format_payload, pop_json_schema_kwargs

    schema, _schema_name, _strict = pop_json_schema_kwargs(kwargs)
    if schema:
        payload["format"] = ollama_format_payload(schema)
    base_url = str(kwargs.get("base_url") or "")

    try:
        response = _do_ollama_request(payload, base_url=base_url, seconds=kwargs.get("local_seconds"))
        response.raise_for_status()
        response_data = response.json()
        
        content = response_data["response"]
        p_tokens = response_data.get("prompt_eval_count", 0)
        c_tokens = response_data.get("eval_count", 0)
        if _OLLAMA_STATUS is not True:
            _log.debug("Ollama generation endpoint reachable.")
            _OLLAMA_STATUS = True

        return content, p_tokens, c_tokens, ""
    except requests.exceptions.RequestException as e:
        if _OLLAMA_STATUS is not False:
            _log.debug("Ollama unreachable (%s); router may use another provider.", type(e).__name__)
            _OLLAMA_STATUS = False
        return _unavailable(e), 0, 0, ""

async def ask_stream(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs):
    global _OLLAMA_STATUS
    if few_shot:
        system += f"\n\nExample Output Pattern:\n{few_shot['output']}"
        prompt = f"Example Action:\n{few_shot['input']}\n\nNow process this action:\n{prompt}"

    model, options = _ollama_options(prompt, system, temperature, max_tokens, kwargs)
    payload = {
        "prompt": prompt,
        "model": model,
        "system": system,
        "stream": True,
        "options": options,
    }

    # The router picks the incremental JSON path based on this provider's declared
    # structured-output tier, so the schema has to reach the request here too.
    from engine.provider_json_schema import ollama_format_payload, pop_json_schema_kwargs

    schema, _schema_name, _strict = pop_json_schema_kwargs(kwargs)
    if schema:
        payload["format"] = ollama_format_payload(schema)
    base_url = str(kwargs.get("base_url") or "")

    from engine.llm_router import set_last_stream_usage
    from engine.providers.stream_lines import post_local

    try:
        async with post_local(_generate_url(base_url), payload, request_timeout()) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if data.get("error"):
                    raise RuntimeError(str(data["error"]))
                chunk = data.get("response", "")
                if chunk:
                    yield chunk
                if data.get("done"):
                    set_last_stream_usage(data.get("prompt_eval_count") or 0, data.get("eval_count") or 0)
                    return
        raise requests.exceptions.ConnectionError("stream ended before the reply was done")
    except Exception as e:
        if _OLLAMA_STATUS is not False:
            _log.debug("Ollama stream unreachable (%s).", type(e).__name__)
            _OLLAMA_STATUS = False
        yield _unavailable(e)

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
