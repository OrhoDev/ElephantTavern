"""
Lightweight connection tests for each provider.
Each test makes the smallest possible API call to verify the key works.
Never used in the main pipeline — only called from the settings UI.
"""

from __future__ import annotations

import asyncio

import httpx

from engine.keys import get_key, get_ollama_base_url

OLLAMA_TIMEOUT = 5.0
API_TIMEOUT = 10.0


async def test_anthropic() -> dict:
    """Test Anthropic API key with a 1-token completion."""
    key = get_key("ANTHROPIC_API_KEY")
    if not key:
        return {"ok": False, "error": "No API key configured"}

    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": "claude-haiku-4-5-20251001",
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        if resp.status_code == 200:
            return {"ok": True, "model": "claude-haiku-4-5-20251001"}
        if resp.status_code == 401:
            return {"ok": False, "error": "Invalid API key"}
        if resp.status_code == 429:
            return {"ok": True, "warning": "Key valid but rate limited"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:100]}"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "Request timed out"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def test_openai() -> dict:
    """Test OpenAI API key."""
    key = get_key("OPENAI_API_KEY")
    if not key:
        return {"ok": False, "error": "No API key configured"}

    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "gpt-4o-mini",
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        if resp.status_code == 200:
            return {"ok": True, "model": "gpt-4o-mini"}
        if resp.status_code == 401:
            return {"ok": False, "error": "Invalid API key"}
        if resp.status_code == 429:
            return {"ok": True, "warning": "Key valid but rate limited"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:100]}"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "Request timed out"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def test_groq() -> dict:
    """Test Groq API key."""
    key = get_key("GROQ_API_KEY")
    if not key:
        return {"ok": False, "error": "No API key configured"}

    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "llama-3.1-8b-instant",
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        if resp.status_code == 200:
            return {"ok": True, "model": "llama-3.1-8b-instant"}
        if resp.status_code == 401:
            return {"ok": False, "error": "Invalid API key"}
        if resp.status_code == 429:
            return {"ok": True, "warning": "Key valid but rate limited"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:100]}"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "Request timed out"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def test_ollama() -> dict:
    """Test Ollama connection by hitting the /api/tags endpoint."""
    base_url = get_ollama_base_url()

    try:
        async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT) as client:
            resp = await client.get(f"{base_url}/api/tags")

        if resp.status_code == 200:
            data = resp.json()
            models = [m["name"] for m in data.get("models", [])]
            return {
                "ok": True,
                "url": base_url,
                "models_available": models,
                "model_count": len(models),
            }
        return {"ok": False, "error": f"Ollama returned HTTP {resp.status_code}"}
    except httpx.ConnectError:
        return {"ok": False, "error": f"Cannot connect to Ollama at {base_url}. Is it running?"}
    except httpx.TimeoutException:
        return {"ok": False, "error": f"Ollama at {base_url} timed out"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def test_all() -> dict:
    """Run all provider tests concurrently."""
    results = await asyncio.gather(
        test_anthropic(),
        test_openai(),
        test_groq(),
        test_ollama(),
        return_exceptions=True,
    )
    providers = ["anthropic", "openai", "groq", "ollama"]
    return {
        provider: (
            result if isinstance(result, dict) else {"ok": False, "error": str(result)}
        )
        for provider, result in zip(providers, results)
    }
