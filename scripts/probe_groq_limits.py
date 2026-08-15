"""Print Groq's rate-limit headers and error body for a single tiny request.

The engine only surfaces `x-ratelimit-reset-tokens` on a 429, which reports the
per-minute token bucket even when a daily quota is what actually blocked the
call. This shows every limit header so you can tell which one is exhausted.

    python scripts/probe_groq_limits.py
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import requests

import engine._module_shims  # noqa: F401
from engine.keys import get_key, load_keys


def main() -> int:
    load_keys()
    key = get_key("GROQ_API_KEY")
    if not key:
        print("No Groq API key configured.")
        return 1

    model = sys.argv[1] if len(sys.argv) > 1 else "llama-3.3-70b-versatile"
    print(f"model: {model}")
    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 1,
        },
        timeout=30,
    )

    print(f"status: {response.status_code}\n")
    print("rate-limit headers:")
    for name, value in sorted(response.headers.items()):
        if "ratelimit" in name.lower() or "retry" in name.lower():
            print(f"  {name}: {value}")

    if response.status_code != 200:
        print("\nbody:")
        print(response.text[:1200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
