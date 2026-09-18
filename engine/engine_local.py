import logging

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from engine.hard_rules import REF_VALIDATE_SYSTEM, compose_validate_prompt
from engine.keys import ollama_url

_log = logging.getLogger(__name__)

TEMPERATURE = 0.30
TOP_K = 40
REQUEST_TIMEOUT = 20
_OLLAMA_STATUS = None

@retry(
    stop=stop_after_attempt(2), # Local model retries once (total 2 attempts) to handle cold starts
    wait=wait_exponential(multiplier=1, min=1, max=5),
    retry=retry_if_exception_type(requests.exceptions.RequestException),
    reraise=True
)
def _do_ollama_request(json_payload):
    return requests.post(
        ollama_url("/api/generate"),
        json=json_payload,
        timeout=REQUEST_TIMEOUT,
    )

def ask(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs):
    global _OLLAMA_STATUS
    if few_shot:
        system += f"\n\nExample Output Pattern:\n{few_shot['output']}"
        prompt = f"Example Action:\n{few_shot['input']}\n\nNow process this action:\n{prompt}"

    temp = TEMPERATURE if temperature is None else float(temperature)
    options = {
        "num_ctx": 4096,
        "temperature": temp,
        "top_k": TOP_K,
        "repeat_penalty": 1.1,
    }
    if max_tokens is not None:
        options["num_predict"] = int(max_tokens)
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

    model = str(kwargs.get("model") or "").strip() or "llama3.1:8b"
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

    try:
        response = _do_ollama_request(payload)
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
        return f"API Error: Local engine unavailable ({type(e).__name__})", 0, 0, ""

async def ask_stream(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs):
    import json
    import asyncio
    global _OLLAMA_STATUS
    if few_shot:
        system += f"\n\nExample Output Pattern:\n{few_shot['output']}"
        prompt = f"Example Action:\n{few_shot['input']}\n\nNow process this action:\n{prompt}"

    temp = TEMPERATURE if temperature is None else float(temperature)
    options = {
        "num_ctx": 4096,
        "temperature": temp,
        "top_k": TOP_K,
        "repeat_penalty": 1.1,
    }
    if max_tokens is not None:
        options["num_predict"] = int(max_tokens)
    seed = kwargs.get("seed")
    if seed is not None:
        try: options["seed"] = int(seed)
        except (TypeError, ValueError): pass
    top_p = kwargs.get("top_p")
    if top_p is not None:
        try: options["top_p"] = float(top_p)
        except (TypeError, ValueError): pass

    model = str(kwargs.get("model") or "").strip() or "llama3.1:8b"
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

    try:
        def _get_stream():
            return requests.post(ollama_url("/api/generate"), json=payload, stream=True, timeout=REQUEST_TIMEOUT)
            
        response = await asyncio.to_thread(_get_stream)
        response.raise_for_status()
        
        for line in response.iter_lines():
            if line:
                decoded = line.decode('utf-8')
                try:
                    data = json.loads(decoded)
                    chunk = data.get("response", "")
                    if chunk:
                        yield chunk
                    if data.get("done"):
                        break
                except json.JSONDecodeError:
                    pass
            await asyncio.sleep(0)
    except Exception as e:
        if _OLLAMA_STATUS is not False:
            _log.debug("Ollama stream unreachable (%s).", type(e).__name__)
            _OLLAMA_STATUS = False
        yield f"API Error: Local engine unavailable ({type(e).__name__})"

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