"""Tests for engine.model_catalog."""

from __future__ import annotations

import asyncio

import pytest

from engine import model_catalog


def test_openrouter_catalog_prepends_synthetic(monkeypatch):
    async def fake_fetch(provider, *, openrouter_query=""):
        assert provider == "openrouter"
        return {
            "provider": "openrouter",
            "ok": True,
            "source": "live",
            "models": [
                {"id": "openrouter/auto", "label": "Auto", "pricing": None},
                {"id": "openrouter/free", "label": "Free", "pricing": None},
                {"id": "meta-llama/llama-3.3-70b-instruct:free", "label": "Llama", "pricing": None},
            ],
            "error": None,
        }

    monkeypatch.setattr(model_catalog, "_fetch_openai_compat_models", fake_fetch)
    model_catalog.invalidate_catalog_cache()
    out = asyncio.run(model_catalog.fetch_model_catalog("openrouter", refresh=True))
    ids = [m["id"] for m in out["models"]]
    assert ids[0] == "openrouter/auto"
    assert "meta-llama/llama-3.3-70b-instruct:free" in ids


def test_catalog_uses_cache(monkeypatch):
    calls = {"n": 0}

    async def fake_ollama():
        calls["n"] += 1
        return {
            "provider": "ollama",
            "ok": True,
            "source": "live",
            "models": [{"id": "llama3.1:8b", "label": "llama3.1:8b", "pricing": None}],
            "error": None,
        }

    monkeypatch.setattr(model_catalog, "_fetch_ollama_models", fake_ollama)
    model_catalog.invalidate_catalog_cache("ollama")

    async def run():
        first = await model_catalog.fetch_model_catalog("ollama", refresh=True)
        second = await model_catalog.fetch_model_catalog("ollama", refresh=False)
        assert first["source"] == "live"
        assert second["source"] == "cache"
        assert calls["n"] == 1

    asyncio.run(run())


def test_openrouter_fetches_without_key(monkeypatch):
    monkeypatch.setattr("engine.model_catalog.get_key", lambda _env: None)

    async def fake_get(url, headers=None):
        class Resp:
            status_code = 200

            def json(self):
                return {
                    "data": [
                        {"id": "openai/gpt-4o", "name": "GPT-4o", "pricing": {"prompt": "0", "completion": "0"}},
                        {"id": "anthropic/claude-sonnet-4.6", "name": "Sonnet", "pricing": {"prompt": "0", "completion": "0"}},
                    ]
                }

        assert "openrouter.ai" in url
        assert "Authorization" not in (headers or {})
        return Resp()

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            return await fake_get(url, headers)

    monkeypatch.setattr(model_catalog.httpx, "AsyncClient", FakeClient)
    model_catalog.invalidate_catalog_cache("openrouter")
    out = asyncio.run(model_catalog.fetch_model_catalog("openrouter", refresh=True))
    assert out["source"] == "live"
    ids = [m["id"] for m in out["models"]]
    assert ids[0] == "openrouter/auto"
    assert "openai/gpt-4o" in ids
    assert len(ids) >= 4


def test_static_openai_has_current_models():
    out = model_catalog._static_catalog("openai")
    ids = [m["id"] for m in out["models"]]
    assert "gpt-4o" in ids
    assert "gpt-5" in ids or "gpt-5.4" in ids
    assert len(ids) > 8


def test_static_fallback_without_key(monkeypatch):
    monkeypatch.setattr("engine.model_catalog.get_key", lambda _env: None)
    model_catalog.invalidate_catalog_cache("groq")
    out = asyncio.run(model_catalog.fetch_model_catalog("groq", refresh=True))
    assert out["source"] == "static"
    assert out["models"]
    assert out["error"]


def test_parse_openrouter_pricing():
    data = {
        "data": [
            {
                "id": "vendor/model",
                "name": "Vendor Model",
                "pricing": {"prompt": "0.000001", "completion": "0.000002"},
            }
        ]
    }
    rows = model_catalog._parse_openrouter_models(data)
    assert rows[0]["id"] == "vendor/model"
    assert rows[0]["pricing"]["prompt"] == pytest.approx(0.000001)
