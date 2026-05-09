import re

def main():
    with open('engine/engine_groq.py', 'r', encoding='utf-8') as f:
        content = f.read()

    if 'import time' not in content:
        content = content.replace('import requests', 'import requests\nimport time')

    # We want to replace the `response = requests.post(...)` block with a retry loop
    # Let's find it.
    
    post_block = """    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        json=payload,
    )"""

    retry_block = """    import time
    max_retries = 3
    base_wait = 2
    response = None
    
    for attempt in range(max_retries):
        try:
            response = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=30
            )
            
            if response.status_code == 429:
                reset_tokens = response.headers.get("x-ratelimit-reset-tokens", "unknown")
                print(f"\\n[GROQ] [WARN] RATE LIMIT REACHED. Reset in {reset_tokens}")
                return f"ERROR: Rate Limit. Resets in {reset_tokens}.", 0, 0, reset_tokens
                
            if response.status_code in [502, 503, 504]:
                print(f"[GROQ] [WARN] API Error {response.status_code}. Retrying ({attempt + 1}/{max_retries})...")
                time.sleep(base_wait ** attempt)
                continue
                
            break # Success or non-retriable error
            
        except requests.exceptions.RequestException as e:
            print(f"[GROQ] [WARN] Request Failed: {e}. Retrying ({attempt + 1}/{max_retries})...")
            if attempt == max_retries - 1:
                return f"API Error: Network failure ({e})", 0, 0, ""
            time.sleep(base_wait ** attempt)
            
    if not response:
        return "API Error: Network failure", 0, 0, ""
"""

    # We need to replace from `response = requests.post` down to `if response.status_code == 429:`
    # Wait, the retry block already handles 429, so we can replace up to the `response_json = response.json()` line
    
    match_str = """    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        json=payload,
    )
    if response.status_code == 429:
        reset_tokens = response.headers.get("x-ratelimit-reset-tokens", "unknown")
        print(f"\\n[GROQ] [WARN] RATE LIMIT REACHED. Reset in {reset_tokens}")
        return f"ERROR: Rate Limit. Resets in {reset_tokens}.", 0, 0, reset_tokens"""

    content = content.replace(match_str, retry_block)

    with open('engine/engine_groq.py', 'w', encoding='utf-8') as f:
        f.write(content)

if __name__ == '__main__':
    main()
