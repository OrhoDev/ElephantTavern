"""Local setup: discover loopback servers, start our Ollama, pull, smoke, accept."""

from __future__ import annotations

from typing import Any, Optional

import requests
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from api.localhost_guard import require_localhost

router = APIRouter(tags=["local-setup"])


def _servers() -> list[dict[str, Any]]:
    from engine.local_discover import discover_local_servers

    return discover_local_servers()


@router.get("/settings/local/discover")
def discover(request: Request):
    require_localhost(request)
    from engine.local_catalog import load_tiers, recommend_tier
    from engine.local_hardware import hardware_snapshot
    from engine.local_pull import pull_status
    from engine.local_state import acceptance
    from engine.ollama_supervisor import models_dir, official_install_hint
    from engine.runtime_fetch import fetch_status

    hw = hardware_snapshot()
    tier = recommend_tier(ram_gb=hw["ram_gb"], vram_gb=hw["vram_gb"])
    return {
        "servers": _servers(),
        "hardware": hw,
        "tiers": load_tiers(),
        "recommended": tier,
        "acceptance": acceptance(),
        "pull": pull_status(),
        "runtime": fetch_status(),
        "models_dir": str(models_dir()),
        "official_hint": official_install_hint(),
        "folder_note": "This app keeps its models in its own folder. They do not show up in official Ollama.",
    }


@router.post("/settings/local/url")
def save_url(request: Request, payload: Optional[dict] = Body(None)):
    require_localhost(request)
    from engine.local_discover import is_loopback_url
    from engine.local_state import save_custom_local_url

    url = str((payload or {}).get("base_url") or "").strip()
    if url and not is_loopback_url(url):
        return JSONResponse({"error": "Only a loopback URL can be saved here."}, status_code=400)
    save_custom_local_url(url)
    return {"status": "saved", "base_url": url}


@router.post("/settings/local/start")
def start_ollama(request: Request, payload: Optional[dict] = Body(None)):
    """Start our private-port Ollama. beside=true is the explicit second-server option."""
    require_localhost(request)
    from engine.ollama_supervisor import models_dir, start_child

    beside = bool((payload or {}).get("beside"))
    rows = _servers()
    if not beside:
        if any(row.get("kind") == "ollama" for row in rows):
            return {
                "ok": True,
                "started": False,
                "fetching": False,
                "reason": "Ollama is already answering.",
                "servers": rows,
            }
        if any(row.get("models") for row in rows):
            return {
                "ok": True,
                "started": False,
                "reason": "A server already has models.",
                "servers": rows,
            }
    started = start_child()
    return {
        **started,
        "models_dir": str(models_dir()),
        "folder_note": "This app keeps its models in its own folder. They do not show up in official Ollama.",
        "servers": _servers(),
        "vram_warning": (
            "The other server may still have a model loaded. Two models at once can run out of VRAM."
            if beside
            else ""
        ),
    }


@router.post("/settings/local/pull")
def pull_model(request: Request, payload: Optional[dict] = Body(None)):
    require_localhost(request)
    from engine.local_pull import start_pull
    from engine.ollama_supervisor import child_record

    tag = str((payload or {}).get("tag") or "").strip()
    base = str((payload or {}).get("base_url") or "").strip()
    if not base:
        child = child_record()
        base = str(child.get("base_url") or "")
    if not base:
        for row in _servers():
            if row.get("kind") == "ollama":
                base = str(row.get("base_url") or "")
                break
    if not base:
        return JSONResponse({"error": "No Ollama to pull into."}, status_code=400)
    result = start_pull(tag, base_url=base)
    code = 200 if result.get("ok", True) and result.get("state") != "error" else 400
    if result.get("error") and result.get("state") != "pulling":
        code = 400
    return JSONResponse(result, status_code=code)


@router.post("/settings/local/pull/cancel")
def pull_cancel(request: Request):
    require_localhost(request)
    from engine.local_pull import cancel_pull

    return cancel_pull()


@router.get("/settings/local/runtime")
def runtime_status(request: Request):
    require_localhost(request)
    from engine.runtime_fetch import fetch_status

    return fetch_status()


@router.post("/settings/local/runtime/cancel")
def runtime_cancel(request: Request):
    require_localhost(request)
    from engine.runtime_fetch import cancel_fetch

    return cancel_fetch()


@router.post("/settings/local/kobold")
def start_kobold_runtime(request: Request, payload: Optional[dict] = Body(None)):
    """Fetch KoboldCpp when they ask. The default build is the smaller nocuda file."""
    require_localhost(request)
    from engine.runtime_fetch import start_kobold

    variant = str((payload or {}).get("variant") or "nocuda")
    if variant not in {"nocuda", "cuda"}:
        return JSONResponse({"error": "Choose nocuda or cuda."}, status_code=400)
    try:
        return start_kobold(variant=variant)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.get("/settings/local/pull")
def pull_state(request: Request):
    require_localhost(request)
    from engine.local_pull import pull_status

    return pull_status()


@router.post("/settings/local/smoke")
def smoke(request: Request, payload: Optional[dict] = Body(None)):
    require_localhost(request)
    from engine.local_discover import server_by_id
    from engine.local_smoke import run_smoke

    server_id = str((payload or {}).get("server_id") or "").strip()
    model = str((payload or {}).get("model") or "").strip()
    server = server_by_id(server_id)
    if server is None:
        return JSONResponse({"error": "That server is not answering."}, status_code=400)
    if model and model not in (server.get("models") or []) and server.get("models"):
        return JSONResponse({"error": "That model is not on this server."}, status_code=400)
    try:
        result = run_smoke(server, model)
    except requests.exceptions.Timeout:
        return JSONResponse(
            {"error": "The model took too long to answer. Try again, or pick a smaller one."},
            status_code=504,
        )
    except Exception as exc:
        return JSONResponse({"error": str(exc)[:200]}, status_code=500)
    return result


@router.post("/settings/local/accept")
def accept(request: Request, payload: Optional[dict] = Body(None)):
    require_localhost(request)
    from engine.local_accept import accept_model
    from engine.local_discover import server_by_id
    from engine.llm_router import invalidate_ollama_probe_cache

    body = payload or {}
    server = server_by_id(str(body.get("server_id") or ""))
    if server is None:
        return JSONResponse({"error": "That server is not answering."}, status_code=400)
    smoke_row = body.get("smoke") if isinstance(body.get("smoke"), dict) else {}
    try:
        record = accept_model(
            server=server,
            model=str(body.get("model") or ""),
            smoke=smoke_row,
            structured=str(body.get("structured") or "same"),
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    try:
        invalidate_ollama_probe_cache()
    except Exception:
        pass
    return {"status": "saved", "acceptance": record}
