"""Fetch provider model catalogs for the settings UI (server-side, keyed)."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from engine.keys import get_key
from engine.local_backends import probe_ollama
from engine.openai_compat_config import (
    FAST_MODELS,
    OPENAI_COMPAT_PROVIDERS,
    STORY_MODELS,
    all_chat_providers,
    get_openai_compat_provider,
    resolve_openai_compat_base_url,
)

logger = logging.getLogger(__name__)

_CATALOG_TTL_S = 12 * 60
_cache: Dict[str, Tuple[float, dict]] = {}

OPENROUTER_SYNTHETIC = (
    {"id": "openrouter/auto", "label": "Auto (OpenRouter picks per prompt)", "pricing": None},
    {"id": "openrouter/free", "label": "Free models router", "pricing": None},
)

_STATIC_ANTHROPIC = (
    "claude-opus-4-6",
    "claude-sonnet-4-6",
    "claude-haiku-4-5-20251001",
    "claude-opus-4-5",
    "claude-sonnet-4-5",
    "claude-3-7-sonnet-latest",
    "claude-3-5-sonnet-latest",
    "claude-3-5-haiku-latest",
    "claude-3-opus-latest",
)

_STATIC_GEMINI = (
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-3-flash-preview",
    "gemini-3-pro-preview",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-embedding-001",
)

_STATIC_OPENAI = (
    "gpt-5.4",
    "gpt-5.3",
    "gpt-5.2",
    "gpt-5.1",
    "gpt-5",
    "gpt-5-mini",
    "gpt-5-nano",
    "gpt-4.1",
    "gpt-4.1-mini",
    "gpt-4.1-nano",
    "gpt-4o",
    "gpt-4o-mini",
    "o4-mini",
    "o3",
    "o3-mini",
    "o1",
    "o1-mini",
    "chatgpt-4o-latest",
    "text-embedding-3-large",
    "text-embedding-3-small",
)

_STATIC_DEEPSEEK = (
    "deepseek-flash",
)

_STATIC_QWEN = (
    "qwen3.7-flash",
)

_STATIC_GROQ = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3-32b",
    "moonshotai/kimi-k2-instruct",
)


def _model_row(model_id: str, *, label: str | None = None, pricing: dict | None = None) -> dict:
    mid = str(model_id or "").strip()
    return {
        "id": mid,
        "label": str(label or mid).strip() or mid,
        "pricing": pricing,
    }


def _static_catalog(provider: str, *, error: str | None = None) -> dict:
    p = str(provider or "").strip().lower()
    ids: List[str] = []
    if p in STORY_MODELS:
        ids.append(STORY_MODELS[p])
    if p in FAST_MODELS:
        v = FAST_MODELS[p]
        if v not in ids:
            ids.append(v)
    spec = get_openai_compat_provider(p)
    if spec and spec.default_model and spec.default_model not in ids:
        ids.append(spec.default_model)
    if p == "anthropic":
        ids.extend(x for x in _STATIC_ANTHROPIC if x not in ids)
    elif p == "gemini":
        ids.extend(x for x in _STATIC_GEMINI if x not in ids)
    elif p == "openai":
        ids.extend(x for x in _STATIC_OPENAI if x not in ids)
    elif p == "groq":
        ids.extend(x for x in _STATIC_GROQ if x not in ids)
    elif p == "deepseek":
        ids.extend(x for x in _STATIC_DEEPSEEK if x not in ids)
    elif p == "qwen":
        ids.extend(x for x in _STATIC_QWEN if x not in ids)
    models = [_model_row(i) for i in ids if i]
    if p == "openrouter":
        models = list(OPENROUTER_SYNTHETIC) + models
    return {
        "provider": p,
        "ok": bool(models),
        "source": "static",
        "models": models,
        "error": error,
    }


def _parse_openai_style_models(data: dict) -> List[dict]:
    rows = data.get("data") if isinstance(data, dict) else None
    out: List[dict] = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        mid = str(row.get("id") or row.get("name") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        label = str(row.get("name") or row.get("display_name") or mid).strip()
        out.append(_model_row(mid, label=label))
    out.sort(key=lambda r: r["id"].lower())
    return out


def _parse_openrouter_models(data: dict) -> List[dict]:
    rows = data.get("data") if isinstance(data, dict) else None
    out: List[dict] = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        mid = str(row.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        label = str(row.get("name") or mid).strip()
        pricing_raw = row.get("pricing") if isinstance(row.get("pricing"), dict) else {}
        pricing = None
        try:
            prompt = float(pricing_raw.get("prompt") or 0)
            completion = float(pricing_raw.get("completion") or 0)
            pricing = {"prompt": prompt, "completion": completion}
        except (TypeError, ValueError):
            pricing = None
        out.append(_model_row(mid, label=label, pricing=pricing))
    return out


async def _fetch_openai_compat_models(provider: str, *, openrouter_query: str = "") -> dict:
    spec = get_openai_compat_provider(provider)
    if not spec:
        return _static_catalog(provider, error=f"Unknown provider '{provider}'")
    key = (get_key(spec.env_key) or "").strip()
    # OpenRouter publishes /models publicly; other OpenAI-compat hosts need a key.
    if not key and provider != "openrouter":
        return _static_catalog(provider, error="No API key configured")

    url = resolve_openai_compat_base_url(spec) + "/models"
    if openrouter_query:
        url = f"{url}?{openrouter_query.lstrip('?')}"
    headers = {
        "Accept": "application/json",
        **dict(spec.extra_headers or {}),
    }
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            return _static_catalog(
                provider,
                error=f"HTTP {resp.status_code}: {resp.text[:120]}",
            )
        data = resp.json()
    except Exception as ex:
        logger.debug("[model_catalog] %s fetch failed: %s", provider, ex)
        return _static_catalog(provider, error=str(ex)[:160])

    if provider == "openrouter":
        parsed = _parse_openrouter_models(data if isinstance(data, dict) else {})
        if not parsed:
            return _static_catalog(provider, error="Empty model list from OpenRouter")
        synth_ids = {m["id"] for m in OPENROUTER_SYNTHETIC}
        merged = list(OPENROUTER_SYNTHETIC)
        for row in parsed:
            if row["id"] in synth_ids:
                continue
            merged.append(row)
        return {
            "provider": provider,
            "ok": True,
            "source": "live",
            "models": merged,
            "error": None,
        }

    parsed = _parse_openai_style_models(data if isinstance(data, dict) else {})
    if not parsed:
        return _static_catalog(provider, error="Empty model list from provider")
    return {
        "provider": provider,
        "ok": True,
        "source": "live",
        "models": parsed,
        "error": None,
    }


def _openai_catalog_keep(model_id: str) -> bool:
    mid = str(model_id or "").strip().lower()
    if not mid:
        return False
    drop = (
        "whisper", "tts-", "dall-e", "davinci", "babbage", "curie", "ada-",
        "moderation", "sora", "realtime", "transcribe", "image-", "audio-",
        "codex-mini", "computer-use",
    )
    if any(tok in mid for tok in drop):
        return False
    return (
        mid.startswith(("gpt-", "o1", "o3", "o4", "chatgpt-", "text-embedding"))
        or mid in {"gpt-4", "gpt-4-turbo", "gpt-3.5-turbo"}
    )

async def _fetch_groq_models() -> dict:
    key = (get_key("GROQ_API_KEY") or "").strip()
    if not key:
        return _static_catalog("groq", error="No API key configured")
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            )
        if resp.status_code != 200:
            return _static_catalog("groq", error=f"HTTP {resp.status_code}")
        parsed = _parse_openai_style_models(resp.json())
        if not parsed:
            return _static_catalog("groq", error="Empty model list")
        return {"provider": "groq", "ok": True, "source": "live", "models": parsed, "error": None}
    except Exception as ex:
        return _static_catalog("groq", error=str(ex)[:160])


async def _fetch_openai_models() -> dict:
    key = (get_key("OPENAI_API_KEY") or "").strip()
    if not key:
        return _static_catalog("openai", error="No API key configured")
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            )
        if resp.status_code != 200:
            return _static_catalog("openai", error=f"HTTP {resp.status_code}")
        parsed = _parse_openai_style_models(resp.json())
        chat = [r for r in parsed if _openai_catalog_keep(r["id"])]
        if not chat:
            chat = parsed
        # Prefer static ordering for well-known ids, then the rest of the live list.
        preferred = [_model_row(i) for i in _STATIC_OPENAI]
        seen = {r["id"] for r in preferred}
        merged = list(preferred)
        for row in chat:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            merged.append(row)
        return {"provider": "openai", "ok": True, "source": "live", "models": merged, "error": None}
    except Exception as ex:
        return _static_catalog("openai", error=str(ex)[:160])


async def _fetch_anthropic_models() -> dict:
    key = (get_key("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        return _static_catalog("anthropic", error="No API key configured")
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "Accept": "application/json",
                },
            )
        if resp.status_code != 200:
            return _static_catalog("anthropic", error=f"HTTP {resp.status_code}")
        data = resp.json()
        rows = data.get("data") if isinstance(data, dict) else None
        out: List[dict] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            mid = str(row.get("id") or row.get("name") or "").strip()
            if mid:
                out.append(_model_row(mid, label=str(row.get("display_name") or mid)))
        out.sort(key=lambda r: r["id"].lower())
        if not out:
            return _static_catalog("anthropic", error="Empty model list")
        return {"provider": "anthropic", "ok": True, "source": "live", "models": out, "error": None}
    except Exception as ex:
        return _static_catalog("anthropic", error=str(ex)[:160])


async def _fetch_gemini_models() -> dict:
    key = (get_key("GEMINI_API_KEY") or "").strip()
    if not key:
        return _static_catalog("gemini", error="No API key configured")

    def _list_sync() -> List[dict]:
        try:
            from google import genai
        except ImportError:
            return []
        client = genai.Client(api_key=key)
        out: List[dict] = []
        for m in client.models.list():
            name = str(getattr(m, "name", "") or "")
            mid = name.split("/")[-1] if "/" in name else name
            mid = mid.strip()
            if not mid:
                continue
            label = str(getattr(m, "display_name", None) or mid)
            out.append(_model_row(mid, label=label))
        out.sort(key=lambda r: r["id"].lower())
        return out

    try:
        import asyncio

        models = await asyncio.to_thread(_list_sync)
        if not models:
            return _static_catalog("gemini", error="Empty model list")
        return {"provider": "gemini", "ok": True, "source": "live", "models": models, "error": None}
    except Exception as ex:
        return _static_catalog("gemini", error=str(ex)[:160])


async def _fetch_ollama_models() -> dict:
    probe = probe_ollama(timeout_s=2.0)
    names = [str(n).strip() for n in (probe.get("models") or []) if str(n).strip()]
    if not names:
        return {
            "provider": "ollama",
            "ok": False,
            "source": "static",
            "models": [_model_row(STORY_MODELS.get("ollama", "llama3.1:8b"))],
            "error": str(probe.get("error") or "Ollama not reachable"),
        }
    return {
        "provider": "ollama",
        "ok": True,
        "source": "live",
        "models": [_model_row(n) for n in names],
        "error": None,
    }


async def fetch_model_catalog(provider: str, *, refresh: bool = False) -> dict:
    """Return normalized catalog payload for settings UI."""
    p = str(provider or "").strip().lower()
    if p not in all_chat_providers():
        return {
            "provider": p,
            "ok": False,
            "source": "static",
            "models": [],
            "error": f"Unknown provider '{p}'",
        }

    now = time.time()
    if not refresh and p in _cache:
        ts, payload = _cache[p]
        if now - ts < _CATALOG_TTL_S:
            cached = dict(payload)
            cached["source"] = "cache"
            return cached

    if p == "ollama":
        result = await _fetch_ollama_models()
    elif p == "openrouter":
        result = await _fetch_openai_compat_models(
            p,
            openrouter_query="output_modalities=text&limit=1000",
        )
    elif p in OPENAI_COMPAT_PROVIDERS and p != "openrouter":
        result = await _fetch_openai_compat_models(p)
    elif p == "groq":
        result = await _fetch_groq_models()
    elif p == "openai":
        result = await _fetch_openai_models()
    elif p == "anthropic":
        result = await _fetch_anthropic_models()
    elif p == "gemini":
        result = await _fetch_gemini_models()
    else:
        result = _static_catalog(p, error="Catalog not implemented for this provider")

    _cache[p] = (now, result)
    return dict(result)


def invalidate_catalog_cache(provider: str | None = None) -> None:
    if provider is None:
        _cache.clear()
        return
    _cache.pop(str(provider).strip().lower(), None)
