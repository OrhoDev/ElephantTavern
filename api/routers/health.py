from __future__ import annotations

import os
from typing import Any, Dict
from fastapi import APIRouter, HTTPException, Query, Request

from api.localhost_guard import require_localhost
from api.state import has_groq_session_override
from engine.keys import get_key
from engine.local_backends import probe_ollama
from engine.local_state import local_ready

router = APIRouter(tags=["health"])


@router.get("/ping")
def api_ping() -> Dict[str, str | bool]:
    """Instant liveness probe - no external calls. Use before /api/health on bootstrap."""
    from api.desktop_presence import desktop_mode

    return {"ok": "true", "desktop": desktop_mode()}


@router.post("/desktop/presence")
def api_desktop_presence(request: Request, client: str = "", bye: int = 0) -> Dict[str, bool]:
    """Browser check-in. Desktop mode quits after the last page is gone.

    Localhost and a paired phone count. An unpaired Wi-Fi client cannot
    keep the process alive.
    """
    from api.desktop_presence import desktop_mode, note_presence
    from api.pairing_gate import request_is_paired, request_is_pairing_exempt

    if desktop_mode() and (request_is_pairing_exempt(request) or request_is_paired(request)):
        note_presence(client, bye=bool(bye))
    return {"ok": True}


def api_health() -> Dict[str, Any]:
    """
    Lightweight inference readiness: env API key presence + optional Groq override in session,
    and Ollama reachability (no LLM calls).

    The HTTP route redacts this for unpaired LAN clients. Call this function
    directly when the process itself needs the full answer.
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
    deepseek = bool(get_key("DEEPSEEK_API_KEY"))
    qwen = bool(get_key("QWEN_API_KEY"))

    # An open Ollama port is not a backend. A local model counts after smoke acceptance.
    probe_ollama(timeout_s=0.35)
    local_ok = bool(local_ready())

    has_cloud = any((
        groq, openai, openrouter, anthropic, cerebras, sambanova,
        mistral, cohere, github_models, gemini, deepseek, qwen,
    ))
    has_any = has_cloud or local_ok

    if not has_any:
        status = "no_backend"
        message = "No AI service yet. Add a key, or finish local setup."
    elif has_cloud and local_ok:
        status = "ok"
        message = "Ready — a key and a local model are both available."
    elif has_cloud:
        status = "ok"
        message = "Ready — at least one cloud key is set."
    else:
        status = "ok"
        message = "Ready — a local model passed setup."

    return {
        "status": status,
        "backends": {
            "groq": groq,
            "ollama": local_ok,
            "openai": openai,
            "openrouter": openrouter,
            "anthropic": anthropic,
        },
        "has_any_backend": has_any,
        "message": message,
        "desktop": (os.environ.get("ELEPHANTTAVERN_DESKTOP") or "").strip() in ("1", "true", "yes"),
    }


@router.get("/health")
def api_health_route(request: Request) -> Dict[str, Any]:
    """Unpaired Wi-Fi clients get liveness only. Provider names stay on this PC and paired phones."""
    from api.pairing_gate import request_is_paired, request_is_pairing_exempt

    if request_is_pairing_exempt(request) or request_is_paired(request):
        return api_health()
    return {"ok": True}


def require_inference_backend() -> None:
    """Refuse Play/Talk LLM routes when no key and no accepted local model."""
    if api_health().get("has_any_backend"):
        return
    raise HTTPException(
        status_code=503,
        detail="No AI service yet. Add a key, or finish local setup.",
    )


@router.get("/lan")
def api_lan(request: Request, port: int = Query(default=0, ge=0, le=65535)) -> Dict[str, Any]:
    """Private LAN URLs for Settings → Phone. Localhost only; keys stay on this machine."""
    require_localhost(request)
    from engine.lan_access import lan_access_payload

    page_port = port if port > 0 else None
    return lan_access_payload(page_port=page_port)
