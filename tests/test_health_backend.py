"""Health empty-state when no keys and Ollama is down."""

import pytest
from fastapi.testclient import TestClient

import api as api_mod


def test_health_no_backend_without_keys_or_ollama(monkeypatch):
    monkeypatch.setattr("api.routers.health.get_key", lambda *a, **k: None)
    monkeypatch.setattr("api.routers.health.has_groq_session_override", lambda: False)
    monkeypatch.setattr(
        "api.routers.health.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    monkeypatch.setattr("api.routers.health.local_ready", lambda: False)
    r = TestClient(api_mod.app).get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "no_backend"
    assert body["has_any_backend"] is False
    assert "key" in body["message"].lower()


def test_turn_without_backend_is_503(monkeypatch):
    from fastapi import HTTPException

    from api.routers.health import require_inference_backend
    from api.routers.play import TurnRequest, play_turn
    from api.state import GAME_SESSION

    monkeypatch.setattr("api.routers.health.get_key", lambda *a, **k: None)
    monkeypatch.setattr("api.routers.health.has_groq_session_override", lambda: False)
    monkeypatch.setattr("api.routers.health.probe_ollama", lambda **k: {"ok": False, "models": []})
    monkeypatch.setattr("api.routers.health.local_ready", lambda: False)
    GAME_SESSION["context"] = {"scene": "Gate"}
    try:
        with pytest.raises(HTTPException) as ei:
            require_inference_backend()
        assert ei.value.status_code == 503
        import asyncio

        async def _go():
            return await play_turn(TurnRequest(user_input="hello", stream=False))

        with pytest.raises(HTTPException) as ei2:
            asyncio.run(_go())
        assert ei2.value.status_code == 503
    finally:
        GAME_SESSION.pop("context", None)
