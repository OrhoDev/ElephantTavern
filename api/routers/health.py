from __future__ import annotations

import os
from typing import Any, Dict

import requests
from fastapi import APIRouter, Query, Request

from api.localhost_guard import require_localhost
from api.state import GAME_SESSION, has_groq_session_override
from engine.keys import get_key, get_ollama_base_url

router = APIRouter(tags=["health"])


def _probe_ollama(timeout_s: float = 1.0) -> bool:
    """Quick Ollama reachability check; never blocks longer than timeout_s."""
    try:
        from engine.keys import ollama_url

        r = requests.get(ollama_url("/api/tags"), timeout=(0.4, timeout_s))
        return bool(r.ok)
    except Exception:
        return False


@router.get("/ping")
def api_ping() -> Dict[str, str]:
    """Instant liveness probe - no external calls. Use before /api/health on bootstrap."""
    return {"ok": "true"}


@router.get("/health")
def api_health() -> Dict[str, Any]:
    """
    Lightweight inference readiness: env API key presence + optional Groq override in session,
    and Ollama reachability (no LLM calls).
    """
    groq_env = bool(get_key("GROQ_API_KEY"))
    groq_sess = has_groq_session_override()
    groq = groq_env or groq_sess

    openai = bool(get_key("OPENAI_API_KEY"))
    openrouter = bool(get_key("OPENROUTER_API_KEY"))
    anthropic = bool(get_key("ANTHROPIC_API_KEY"))
    cerebras = bool(get_key("CEREBRAS_API_KEY"))
    sambanova = bool(get_key("SAMBANOVA_API_KEY"))
    mistral = bool(get_key("MISTRAL_API_KEY"))
    cohere = bool(get_key("COHERE_API_KEY"))
    github_models = bool(get_key("GITHUB_MODELS_TOKEN"))
    gemini = bool(get_key("GEMINI_API_KEY"))

    ollama = _probe_ollama(0.35)

    has_cloud = any((
        groq, openai, openrouter, anthropic, cerebras, sambanova,
        mistral, cohere, github_models, gemini,
    ))
    has_any = has_cloud or ollama

    if not has_any:
        status = "no_backend"
        message = "No AI service yet. Add a key in Settings, or start Ollama on this computer."
    elif has_cloud and ollama:
        status = "ok"
        message = "Ready — cloud keys and Ollama are both available."
    elif has_cloud:
        status = "ok"
        message = "Ready — at least one cloud key is set."
    else:
        status = "degraded"
        message = "Using Ollama only. Add a cloud key in Settings if you want a backup."

    return {
        "status": status,
        "backends": {
            "groq": groq,
            "ollama": ollama,
            "openai": openai,
            "openrouter": openrouter,
            "anthropic": anthropic,
        },
        "has_any_backend": has_any,
        "message": message,
        "desktop": (os.environ.get("ELEPHANTTAVERN_DESKTOP") or "").strip() in ("1", "true", "yes"),
    }


@router.get("/lan")
def api_lan(request: Request, port: int = Query(default=0, ge=0, le=65535)) -> Dict[str, Any]:
    """Private LAN URLs for Settings → Phone. Localhost only; keys stay on this machine."""
    require_localhost(request)
    from engine.lan_access import lan_access_payload

    page_port = port if port > 0 else None
    return lan_access_payload(page_port=page_port)
