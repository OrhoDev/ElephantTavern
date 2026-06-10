"""Sprint 3 API tests."""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

import api as api_mod


def _client():
    return TestClient(api_mod.app)


def test_embedding_health_endpoint_shallow(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = _client().get("/api/settings/embedding/health")
    assert r.status_code == 200
    data = r.json()
    assert data["provider"] == "openai"
    assert data["available"] is True
    assert "expected_dimensions" in data


@patch("engine.embedding.embed_text_with_meta")
@patch("engine.embedding.probe_embedder", return_value=True)
def test_embedding_health_endpoint_deep(mock_probe, mock_embed, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    mock_embed.return_value = ([0.1] * 768, "openai:text-embedding-3-small")
    r = _client().get("/api/settings/embedding/health?deep=1")
    assert r.status_code == 200
    data = r.json()
    assert data["probe_ok"] is True
    assert data["dimensions"] == 768
    mock_probe.assert_called()
    mock_embed.assert_called()
