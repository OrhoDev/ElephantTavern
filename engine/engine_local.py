import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from engine.hard_rules import REF_VALIDATE_SYSTEM, compose_validate_prompt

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
        "http://localhost:11434/api/generate",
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

    payload = {
        "prompt": prompt,
        "model": "qwen2.5:7b",
        "system": system,
        "stream": False,
        "options": options,
    }

    try:
        response = _do_ollama_request(payload)
        response.raise_for_status()
        response_data = response.json()
        
        content = response_data["response"]
        p_tokens = response_data.get("prompt_eval_count", 0)
        c_tokens = response_data.get("eval_count", 0)
        if _OLLAMA_STATUS is not True:
            print("[LOCAL MODEL] Ollama generation endpoint reachable.")
            _OLLAMA_STATUS = True
        
        return content, p_tokens, c_tokens, ""
    except requests.exceptions.RequestException as e:
        if _OLLAMA_STATUS is not False:
            print("[LOCAL MODEL] Ollama generation endpoint unreachable.")
            _OLLAMA_STATUS = False
        print(f"\n[ENGINE ERROR]: Local AI failed to respond (Is Ollama running?). Detail: {e}")
        return "(Local engine error.)", 0, 0, ""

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