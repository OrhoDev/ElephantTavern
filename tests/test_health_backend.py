"""Health empty-state when no keys and Ollama is down."""

from fastapi.testclient import TestClient

import api as api_mod


def test_health_no_backend_without_keys_or_ollama(monkeypatch):
    monkeypatch.setattr("api.routers.health.get_key", lambda *a, **k: None)
    monkeypatch.setattr("api.routers.health.has_groq_session_override", lambda: False)
    monkeypatch.setattr(
        "api.routers.health.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    r = TestClient(api_mod.app).get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "no_backend"
    assert body["has_any_backend"] is False
    assert "key" in body["message"].lower()
