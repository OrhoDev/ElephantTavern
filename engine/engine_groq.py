import requests
from dotenv import load_dotenv
import os

load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

TEMPERATURE = 0.4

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
):
    messages = [{"role": "system", "content": system}]

    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})

    messages.append({"role": "user", "content": prompt})

    temp = TEMPERATURE if temperature is None else float(temperature)
    mt = 1024 if max_tokens is None else int(max_tokens)
    key = (api_key or "").strip() or GROQ_API_KEY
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

    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        json=payload,
    )
    if response.status_code == 429:
        reset_tokens = response.headers.get("x-ratelimit-reset-tokens", "unknown")
        print(f"\n[GROQ] [WARN] RATE LIMIT REACHED. Reset in {reset_tokens}")
        return f"ERROR: Rate Limit. Resets in {reset_tokens}.", 0, 0, reset_tokens

    response_json = response.json()
    
    if response.status_code != 200 or "choices" not in response_json:
        print(f"[GROQ] [ERROR] API ERROR ({response.status_code}): {response_json}")
        return f"API Error: {response_json}", 0, 0, ""
    
    # Successful request
    print(f"[GROQ] [SUCCESS] Success. Remaining Tokens: {response.headers.get('x-ratelimit-remaining-tokens', 'N/A')}")
    
    content = response_json["choices"][0]["message"]["content"]
    usage = response_json.get("usage", {})
    
    return content, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), ""

REF_VALIDATE_SYSTEM = """You are a pre-narration referee for a roleplay engine.
Output only VALID or INVALID: [reason].

ALWAYS VALID:
- The player declares their character spoke, moved, gestured, looked, walked, or gave orders.
- Mundane social interaction that does not invoke a named superhuman ability.

INVALID only when:
- They explicitly name or clearly use a technique/ability NOT listed in <available_abilities>, OR
- The action flatly contradicts <world_rules> or an impossible physical state in <scene>.

Never mark INVALID because "the narrator must not voice the player" — that is a narration rule, not a validity rule."""


def validate(response, world_rules, scene, technique_summary, player_character: str = ""):
    who = (player_character or "the player character").strip()
    prompt = f"""Player character: {who}
<world_rules>\n{world_rules}\n</world_rules>
<scene>\n{scene}\n</scene>
<available_abilities>\n{technique_summary}\n</available_abilities>

Does this action violate world mechanics or use a forbidden ability?
Output EXACTLY one of these two formats. No other text:
VALID
INVALID: [State the exact mechanical reason why it fails]

User Action: {response}"""

    return ask(
        prompt,
        system=REF_VALIDATE_SYSTEM,
        temperature=0.0,
        max_tokens=128,
    )