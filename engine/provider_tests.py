"""
Lightweight connection tests for each provider.
Each test makes the smallest possible API call to verify the key works.
Never used in the main pipeline - only called from the settings UI.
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
                    "model": "openai/gpt-oss-20b",
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        if resp.status_code == 200:
            return {"ok": True, "model": "openai/gpt-oss-20b"}
        if resp.status_code == 401:
            return {"ok": False, "error": "Invalid API key"}
        if resp.status_code == 429:
            return {"ok": True, "warning": "Key valid but rate limited"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:100]}"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "Request timed out"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def test_gemini() -> dict:
    """Test Google AI Studio (Gemini) API key with a 1-token completion."""
    key = get_key("GEMINI_API_KEY")
    if not key:
        return {"ok": False, "error": "No API key configured"}

    def _probe() -> dict:
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            return {"ok": False, "error": "'google-genai' package not installed"}

        try:
            client = genai.Client(api_key=key)
            # gemini-2.5-flash allocates "thinking" tokens; max_output_tokens=1
            # often yields an empty .text even when the call succeeded.
            response = client.models.generate_content(
                model="gemini-3.5-flash",
                contents="Reply with exactly: ok",
                config=types.GenerateContentConfig(max_output_tokens=64),
            )
            from engine.engine_gemini import _extract_visible_text

            if _extract_visible_text(response).strip():
                return {"ok": True, "model": "gemini-3.5-flash"}
            return {"ok": False, "error": "Empty response from Gemini"}
        except Exception as e:
            err = str(e)
            if "API_KEY_INVALID" in err or "401" in err or "permission" in err.lower():
                return {"ok": False, "error": "Invalid API key"}
            if "429" in err or "RESOURCE_EXHAUSTED" in err:
                return {"ok": True, "warning": "Key valid but rate limited"}
            return {"ok": False, "error": err[:200]}

    try:
        return await asyncio.to_thread(_probe)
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


async def test_openai_compat(provider: str) -> dict:
    """Test an OpenAI-compatible free-tier provider with a 1-token completion."""
    from engine.openai_compat_config import (
        get_openai_compat_provider,
        resolve_openai_compat_base_url,
        resolve_openai_compat_model,
    )

    spec = get_openai_compat_provider(provider)
    if not spec:
        return {"ok": False, "error": f"Unknown provider: {provider}"}
    key = get_key(spec.env_key)
    if not key:
        return {"ok": False, "error": "No API key configured"}

    url = resolve_openai_compat_base_url(spec) + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        **dict(spec.extra_headers or {}),
    }
    payload = {
        "model": resolve_openai_compat_model(spec),
        "max_tokens": 8,
        "messages": [{"role": "user", "content": "Reply with exactly: ok"}],
    }
    if str(provider or "").strip().lower() == "deepseek":
        payload["thinking"] = {"type": "disabled"}
    if str(provider or "").strip().lower() == "qwen":
        payload["enable_thinking"] = False
    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT) as client:
            resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code == 200:
            return {"ok": True, "model": spec.default_model}
        if resp.status_code == 401:
            return {"ok": False, "error": "Invalid API key"}
        if resp.status_code == 429:
            return {"ok": True, "warning": "Key valid but rate limited"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:160]}"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "Request timed out"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def test_cerebras() -> dict:
    return await test_openai_compat("cerebras")


async def test_sambanova() -> dict:
    return await test_openai_compat("sambanova")


async def test_openrouter() -> dict:
    return await test_openai_compat("openrouter")


async def test_mistral() -> dict:
    return await test_openai_compat("mistral")


async def test_github_models() -> dict:
    return await test_openai_compat("github_models")


async def test_cohere() -> dict:
    return await test_openai_compat("cohere")


async def test_deepseek() -> dict:
    return await test_openai_compat("deepseek")


async def test_qwen() -> dict:
    return await test_openai_compat("qwen")


async def test_all() -> dict:
    """Run all provider tests concurrently."""
    providers = [
        "anthropic",
        "openai",
        "groq",
        "gemini",
        "cerebras",
        "sambanova",
        "openrouter",
        "mistral",
        "github_models",
        "cohere",
        "deepseek",
        "qwen",
        "ollama",
    ]
    coros = [
        test_anthropic(),
        test_openai(),
        test_groq(),
        test_gemini(),
        test_cerebras(),
        test_sambanova(),
        test_openrouter(),
        test_mistral(),
        test_github_models(),
        test_cohere(),
        test_deepseek(),
        test_qwen(),
        test_ollama(),
    ]
    results = await asyncio.gather(*coros, return_exceptions=True)
    return {
        provider: (
            result if isinstance(result, dict) else {"ok": False, "error": str(result)}
        )
        for provider, result in zip(providers, results)
    }
