import requests
from dotenv import load_dotenv
import os

load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

TEMPERATURE = 0.4

def ask(prompt, system="", few_shot=None, temperature=None, max_tokens=None):
    messages =[{"role": "system", "content": system}]

    if few_shot:
        messages.append({"role": "user", "content": few_shot["input"]})
        messages.append({"role": "assistant", "content": few_shot["output"]})

    messages.append({"role": "user", "content": prompt})

    temp = TEMPERATURE if temperature is None else float(temperature)
    mt = 1024 if max_tokens is None else int(max_tokens)

    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        },
        json={
            "model": "llama-3.3-70b-versatile",  
            "messages": messages,
            "temperature": temp,
            "max_tokens": mt,
        }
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

def validate(response, world_rules, scene, technique_summary):
    prompt = f"""You are a strict logic engine.
<world_rules>\n{world_rules}\n</world_rules>
<scene>\n{scene}\n</scene>
<available_abilities>\n{technique_summary}\n</available_abilities>

Evaluate the user's intended action. Does it violate physics, or use a technique they do not possess?
Output EXACTLY one of these two formats. No other text:
VALID
INVALID: [State the exact mechanical reason why it fails]

User Action: {response}"""
    
    # Because ask() returns (content, p_tokens, c_tokens), 
    # validate() will seamlessly return that same tuple back to chat.py!
    return ask(
        prompt,
        system="You are a strict referee. Output only VALID or INVALID: [reason].",
        temperature=0.0,
        max_tokens=128,
    )