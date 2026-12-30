from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from api.localhost_guard import require_localhost
from api.state import GLOBAL_STATUS

router = APIRouter(tags=["settings"])


@router.get("/api_status")
def get_api_status():
    """Returns the current status of the AI API (Groq)."""
    return dict(GLOBAL_STATUS)


@router.post("/admin/backfill-embeddings")
async def trigger_backfill(request: Request):
    """
    Trigger a one-shot background pass that generates embeddings for all events
    that don't have one yet. Safe to call multiple times. Progress in server logs.
    """
    require_localhost(request)
    import threading
    from engine.memory.retrieval import backfill_embeddings
    thread = threading.Thread(target=backfill_embeddings, daemon=True)
    thread.start()
    return {"status": "backfill started", "check": "server logs for progress"}

_MODEL_PROVIDER_CHOICES = None  # resolved lazily from engine.openai_compat_config

def _model_provider_choices() -> set[str]:
    global _MODEL_PROVIDER_CHOICES
    if _MODEL_PROVIDER_CHOICES is None:
        from engine.openai_compat_config import all_chat_providers

        _MODEL_PROVIDER_CHOICES = set(all_chat_providers())
    return _MODEL_PROVIDER_CHOICES

def _normalize_and_validate_model_assignments(task: str, raw_assignments: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_assignments, list) or not raw_assignments:
        raise ValueError("At least one assignment required")

    out: List[Dict[str, Any]] = []
    for i, raw in enumerate(raw_assignments):
        if not isinstance(raw, dict):
            raise ValueError(f"Assignment #{i + 1} must be an object")

        provider = str(raw.get("provider", "")).strip().lower()
        model = str(raw.get("model", "")).strip()
        if provider not in _model_provider_choices():
            raise ValueError(
                f"Assignment #{i + 1}: invalid provider '{provider}'. "
                f"Allowed: {', '.join(sorted(_model_provider_choices()))}"
            )
        if not model:
            raise ValueError(f"Assignment #{i + 1}: model is required")

        try:
            max_tokens = int(raw.get("max_tokens"))
        except Exception:
            raise ValueError(f"Assignment #{i + 1}: max_tokens must be an integer")
        if not (0 <= max_tokens <= 32000):
            raise ValueError(f"Assignment #{i + 1}: max_tokens must be between 0 and 32000")

        try:
            temperature = float(raw.get("temperature"))
        except Exception:
            raise ValueError(f"Assignment #{i + 1}: temperature must be a number")
        if not (0.0 <= temperature <= 2.0):
            raise ValueError(f"Assignment #{i + 1}: temperature must be between 0.0 and 2.0")

        from engine.model_config import normalize_or_model_route

        route = normalize_or_model_route(
            raw.get("or_model_route"),
            primary=model,
            provider=provider,
        )
        if route and route[0] != model:
            model = route[0]

        row: Dict[str, Any] = {
            "provider": provider,
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if route:
            row["or_model_route"] = route
        out.append(row)

    if task == "embedder":
        if len(out) != 1:
            raise ValueError("Embedder task must have exactly one assignment")
        emb = out[0]
        if emb["provider"] != "ollama":
            raise ValueError("Embedder task must use provider 'ollama'")
        if emb["max_tokens"] != 0:
            raise ValueError("Embedder task must use max_tokens=0")
        if emb["temperature"] != 0.0:
            raise ValueError("Embedder task must use temperature=0.0")

    return out

@router.get("/settings/models/catalog")
async def get_model_catalog_route(
    provider: str = "",
    refresh: int = 0,
):
    """Live provider model list for settings UI (uses server API keys; no secrets in response)."""
    from engine.model_catalog import fetch_model_catalog

    prov = str(provider or "").strip().lower()
    if not prov:
        return JSONResponse({"error": "provider query parameter is required"}, status_code=400)
    payload = await fetch_model_catalog(prov, refresh=bool(refresh))
    return payload


@router.get("/settings/models")
def get_model_settings():
    """Return stored routing config for all tasks, plus the live routing mode."""
    from engine.model_config import (
        build_ready_routing,
        configured_chat_providers,
        get_routing_config,
        get_stored_routing_config,
        load_routing_mode,
        ROUTING_MODE_LOCAL,
    )
    from engine.local_state import local_ready

    def _payload(config):
        return {
            task: {
                "assignments": [
                    {
                        "provider": a.provider,
                        "model": a.model,
                        "max_tokens": a.max_tokens,
                        "temperature": a.temperature,
                        "or_model_route": list(a.or_model_route or []),
                    }
                    for a in chain.assignments
                ]
            }
            for task, chain in config.items()
        }

    from engine.openai_compat_config import FAST_MODELS, STORY_MODELS

    stored = get_stored_routing_config()
    payload = _payload(stored)
    mode = load_routing_mode()
    payload["routing_mode"] = mode
    live = get_routing_config()
    display_live = False
    if mode != ROUTING_MODE_LOCAL and not configured_chat_providers(ollama_ok=bool(local_ready())):
        live = build_ready_routing()
        display_live = True
    payload["live"] = _payload(live)
    payload["display_live"] = display_live
    payload["provider_defaults"] = {"story": dict(STORY_MODELS), "fast": dict(FAST_MODELS)}
    return payload


@router.post("/settings/models/routing-mode")
def set_routing_mode_route(payload: dict, request: Request):
    """Switch live routing between saved cloud chains and Ollama-only overlay."""
    require_localhost(request)
    from engine.model_config import save_routing_mode

    try:
        mode = save_routing_mode((payload or {}).get("mode"))
        return {"status": "saved", "mode": mode}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.post("/settings/models/apply-free-tier")
def apply_free_tier_models(request: Request, payload: Optional[dict] = Body(None)):
    """Apply cheap-provider order. Configured keys still jump to the front."""
    require_localhost(request)
    from engine.model_config import apply_free_tier_routing_preset, build_free_tier_routing

    prefer = str((payload or {}).get("prefer") or "").strip().lower() or None
    tasks = apply_free_tier_routing_preset(prefer=prefer)
    routing = build_free_tier_routing(prefer=prefer)
    return {
        "status": "applied",
        "tasks": tasks,
        "prefer": prefer,
        "priority": [a.provider for a in routing["narrator"].assignments],
    }


@router.post("/settings/models/apply-ready")
def apply_ready_models(request: Request, payload: Optional[dict] = Body(None)):
    """First-run routing: the working provider is narrator hop 0."""
    require_localhost(request)
    from engine.model_config import apply_ready_routing_preset, build_ready_routing

    prefer = str((payload or {}).get("prefer") or "").strip().lower() or None
    tasks = apply_ready_routing_preset(prefer=prefer)
    routing = build_ready_routing(prefer=prefer)
    return {
        "status": "applied",
        "tasks": tasks,
        "prefer": prefer,
        "priority": [a.provider for a in routing["narrator"].assignments],
    }


@router.post("/settings/models/simple")
def apply_simple_models(request: Request, payload: Optional[dict] = Body(None)):
    """Set Story (narrator) or Fast jobs from two controls."""
    require_localhost(request)
    from engine.model_config import apply_simple_role

    try:
        tasks = apply_simple_role(
            str((payload or {}).get("role") or ""),
            str((payload or {}).get("provider") or ""),
            str((payload or {}).get("model") or ""),
        )
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return {"status": "saved", "tasks": tasks}


@router.get("/settings/local-backends")
def get_local_backends(request: Request):
    """Ollama tags + LM Studio probe (host only)."""
    require_localhost(request)
    from engine.local_backends import local_backends_payload

    return local_backends_payload()


@router.post("/settings/models/{task}/reset")
def reset_task_model(task: str, request: Request):
    """Reset a task's model config to the compiled default."""
    require_localhost(request)
    from engine.model_config import DEFAULT_ROUTING, _ensure_model_config_table, _get_db
    if task not in DEFAULT_ROUTING:
        return JSONResponse({"error": f"Unknown task '{task}'"}, status_code=400)
    try:
        _ensure_model_config_table()
        conn = _get_db()
        try:
            conn.execute("DELETE FROM model_config WHERE task = ?", (task,))
            conn.commit()
        finally:
            conn.close()
        return {"status": "reset", "task": task}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@router.post("/settings/models/{task}")
def update_task_model(task: str, payload: dict, request: Request):
    """Update the model assignment for a specific task."""
    require_localhost(request)
    from engine.model_config import (
        DEFAULT_ROUTING, ModelAssignment, FallbackChain, save_task_config
    )
    if task not in DEFAULT_ROUTING:
        return JSONResponse({"error": f"Unknown task '{task}'"}, status_code=400)
    try:
        normalized = _normalize_and_validate_model_assignments(task, payload.get("assignments"))
        assignments = [ModelAssignment(**a) for a in normalized]
        chain = FallbackChain(assignments)
        save_task_config(task, chain)
        return {"status": "saved", "task": task}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@router.get("/keys")
async def get_key_status_route(request: Request):
    """Return masked status of all configured keys."""
    require_localhost(request)
    from engine.keys import get_all_key_status
    return get_all_key_status()

@router.post("/keys/{key_name}")
async def update_key_route(key_name: str, payload: dict, request: Request):
    """Set or update an API key."""
    require_localhost(request)
    from engine.keys import MANAGED_KEYS, set_key

    if key_name not in MANAGED_KEYS:
        raise HTTPException(status_code=400, detail=f"Unknown key: {key_name}")

    value = str(payload.get("value", "")).strip()
    if not value:
        raise HTTPException(status_code=400, detail="Value cannot be empty")

    try:
        set_key(key_name, value)
        return {"status": "saved", "key": key_name}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/keys/{key_name}")
async def delete_key_route(key_name: str, request: Request):
    """Clear an API key."""
    require_localhost(request)
    from engine.keys import MANAGED_KEYS, clear_key

    if key_name not in MANAGED_KEYS:
        raise HTTPException(status_code=400, detail=f"Unknown key: {key_name}")

    clear_key(key_name)
    return {"status": "cleared", "key": key_name}

@router.post("/keys/test/all")
async def test_all_providers_route(request: Request):
    """Test all providers concurrently."""
    require_localhost(request)
    from engine.provider_tests import test_all
    return await test_all()

@router.post("/keys/test/{provider}")
async def test_provider_route(provider: str, request: Request):
    """Test connection to a specific provider."""
    require_localhost(request)
    from engine.provider_tests import (
        test_anthropic,
        test_cerebras,
        test_cohere,
        test_deepseek,
        test_gemini,
        test_qwen,
        test_github_models,
        test_groq,
        test_mistral,
        test_ollama,
        test_openai,
        test_openrouter,
        test_sambanova,
    )

    tests = {
        "anthropic": test_anthropic,
        "openai": test_openai,
        "groq": test_groq,
        "gemini": test_gemini,
        "cerebras": test_cerebras,
        "sambanova": test_sambanova,
        "openrouter": test_openrouter,
        "mistral": test_mistral,
        "github_models": test_github_models,
        "cohere": test_cohere,
        "deepseek": test_deepseek,
        "qwen": test_qwen,
        "ollama": test_ollama,
    }

    if provider not in tests:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")

    return await tests[provider]()

@router.post("/connect/openrouter")
def connect_openrouter(request: Request):
    """The OpenRouter page that gives this app a key."""
    require_localhost(request)
    from engine.openrouter_connect import start

    return {"url": start(request.url.port or 8000)}


@router.get("/connect/openrouter")
def connect_openrouter_status(request: Request):
    require_localhost(request)
    from engine.openrouter_connect import status

    return status()


@router.get("/connect/openrouter/back")
def connect_openrouter_back(request: Request, code: str = "", state: str = ""):
    """OpenRouter sends the browser here after the player allowed the app."""
    require_localhost(request)
    from engine import openrouter_connect
    from engine.keys import set_key
    from engine.model_config import apply_ready_routing_preset

    try:
        set_key("OPENROUTER_API_KEY", openrouter_connect.finish(code, state))
        apply_ready_routing_preset(prefer="openrouter")
        openrouter_connect.done()
        title, text, status_code = "Connected", "OpenRouter is ready. Close this tab and go back to ElephantTavern.", 200
    except openrouter_connect.ConnectError as exc:
        title, text, status_code = "Not connected", str(exc), 400
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{title}</title>"
        "<style>body{font:18px system-ui;background:#141416;color:#e4e4e7;display:grid;place-content:center;"
        "height:100vh;margin:0;text-align:center}</style>"
        f"<main><h1>{title}</h1><p>{text}</p></main>",
        status_code=status_code,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )


@router.get("/settings/budget")
def get_budget_settings():
    """Return current token budget config, including prompt waterfall shares."""
    import dataclasses
    from engine.model_config import load_budget_config
    return dataclasses.asdict(load_budget_config())


@router.post("/settings/budget")
def update_budget_settings(payload: dict, request: Request):
    """Update token budget config."""
    require_localhost(request)
    from engine.model_config import TokenBudgetConfig, load_budget_config, save_budget_config
    import dataclasses
    known = {f.name for f in dataclasses.fields(TokenBudgetConfig)}
    merged = dataclasses.asdict(load_budget_config())
    merged.update({k: v for k, v in (payload or {}).items() if k in known})
    try:
        budget = TokenBudgetConfig(**merged)
        save_budget_config(budget)
        return {"status": "saved"}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@router.get("/settings/gemini-safety")
def get_gemini_safety_settings():
    """Fixed least-restrictive Gemini SDK threshold. No host-side content filter."""
    from engine.gemini_safety import DEFAULT_THRESHOLD

    return {
        "threshold": DEFAULT_THRESHOLD,
        "default": DEFAULT_THRESHOLD,
        "host_filters": False,
        "locked": True,
    }


@router.post("/settings/gemini-safety")
def update_gemini_safety_settings(payload: dict, request: Request):
    """Gemini safety is fixed to least-restrictive; writes are ignored."""
    require_localhost(request)
    from engine.gemini_safety import DEFAULT_THRESHOLD

    return {
        "status": "unchanged",
        "threshold": DEFAULT_THRESHOLD,
        "host_filters": False,
        "locked": True,
    }


@router.get("/settings/embedding")
def get_embedding_settings():
    """Return global embedding provider settings (world config.json may override)."""
    from engine.model_config import load_embedding_config
    emb = load_embedding_config()
    return {
        "embedding_provider": emb.embedding_provider,
        "embedding_model": emb.embedding_model,
        "embedding_dimensions": emb.embedding_dimensions,
    }

@router.post("/settings/embedding")
def update_embedding_settings(payload: dict, request: Request):
    """Update global embedding provider settings."""
    require_localhost(request)
    from engine.model_config import EmbeddingConfig, save_embedding_config
    try:
        from engine.model_config import _normalize_embedding_provider_model

        provider = str(payload.get("embedding_provider") or "auto").strip().lower()
        provider, model = _normalize_embedding_provider_model(
            provider, str(payload.get("embedding_model") or "").strip()
        )
        emb = EmbeddingConfig(
            embedding_provider=provider,
            embedding_model=model,
            embedding_dimensions=int(payload.get("embedding_dimensions") or 768),
        )
        save_embedding_config(emb)
        return {"status": "saved"}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@router.get("/settings/embedding/health")
def get_embedding_health(deep: bool = False):
    """Resolved embedding provider, fallback chain, and optional live probe."""
    from engine.model_config import load_embedding_config
    from engine.embedding import (
        embed_text_with_meta,
        embedding_attempt_chain,
        resolve_embedding_settings,
        vec_dim_ok,
    )
    from engine.memory.vec_index import index_status

    emb = load_embedding_config()
    cfg = {
        "rag": {
            "embedding_provider": emb.embedding_provider,
            "embedding_model": emb.embedding_model,
            "embedding_dimensions": emb.embedding_dimensions,
        }
    }
    chain = embedding_attempt_chain(cfg)
    settings = chain[0] if chain else resolve_embedding_settings(cfg)
    configured = bool(chain)
    probe_ok = False
    dim = 0
    message = ""
    model_key = settings.model_key

    if not configured:
        message = "No provider configured."
    elif deep:
        try:
            vec, model_key = embed_text_with_meta("embedding health check", cfg)
            probe_ok = bool(vec) and vec_dim_ok(vec, settings.dimensions)
            dim = len(vec) if vec else 0
            if not probe_ok:
                message = f"No reachable embedder (expected {settings.dimensions} dims)."
        except Exception as ex:
            message = str(ex)

    expected = int(settings.dimensions or 0)
    live = index_status()
    live_width = int(live.get("width") or 0)
    vec_indexable = bool(live_width) and expected == live_width and not live.get("rebuilding")
    if live.get("rebuilding"):
        target = int(live.get("target_width") or live_width or expected)
        message = f"Rebuilding the semantic index at {target} dimensions."
    elif configured and live_width and expected and expected != live_width and not message:
        message = (
            f"Semantic index is {live_width}-d. "
            f"A {expected}-d embedder rebuilds it from stored turns."
        )

    return {
        "provider": settings.provider,
        "model": settings.model,
        "model_key": model_key,
        "available": configured,
        "probe_ok": probe_ok if deep else configured,
        "deep": bool(deep),
        "dimensions": dim or settings.dimensions,
        "expected_dimensions": settings.dimensions,
        "vec_index_dimensions": live_width,
        "vec_indexable": vec_indexable,
        "message": message,
        "chain": [s.model_key for s in chain],
    }


@router.get("/settings/prose_markers")
def get_prose_markers():
    """App-wide RP wrappers for narration, action, dialogue, and thought."""
    from engine.message_format import load_prose_markers

    return {"status": "ok", "markers": load_prose_markers()}


@router.post("/settings/prose_markers")
def post_prose_markers(payload: dict):
    """Save app-wide RP wrappers. Empty string = unmarked plain text for that role."""
    from engine.message_format import load_prose_markers, save_prose_markers
    from engine.user_input_segments import PROSE_MARKER_ROLES

    body = payload.get("markers") if isinstance(payload.get("markers"), dict) else payload
    current = load_prose_markers()
    if isinstance(body, dict):
        for role in PROSE_MARKER_ROLES:
            if role in body:
                current[role] = body.get(role)
    return {"status": "ok", "markers": save_prose_markers(current)}


@router.get("/settings/prompt_overrides")
def get_prompt_overrides(request: Request, set: str = ""):
    """Prompts and numbers of one tuning set. The empty id is the main set."""
    require_localhost(request)
    from engine.prompt_overrides import public_payload

    try:
        return {"status": "ok", **public_payload(set)}
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


@router.post("/settings/prompt_overrides")
def post_prompt_overrides(payload: dict, request: Request):
    """Save or reset one prompt section or number. Blank text omits a story block."""
    require_localhost(request)
    from engine.prompt_overrides import public_payload, reset_section, save_knob, save_section

    body = payload or {}
    section = str(body.get("section") or "").strip()
    set_id = str(body.get("set") or "")
    try:
        if body.get("knob"):
            save_knob(str(body["knob"]), body.get("value"), set_id)
        elif body.get("reset"):
            reset_section(section, set_id)
        else:
            if "text" not in body:
                raise ValueError("text required")
            text = body.get("text")
            if text is None:
                text = ""
            save_section(section, text, set_id)
        return {"status": "ok", **public_payload(set_id)}
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.get("/settings/tuning/file")
def get_tuning_file(request: Request, set: str = ""):
    require_localhost(request)
    from engine.prompt_overrides import export_set

    try:
        return export_set(set)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


@router.post("/settings/tuning/sets")
def post_tuning_sets(payload: dict, request: Request):
    """Make, load, rename, clear or delete a tuning set, or choose where it is used."""
    require_localhost(request)
    from engine import prompt_overrides as tuning

    body = payload or {}
    action, set_id, left_out = body.get("action"), str(body.get("set") or ""), []
    try:
        if action == "create":
            set_id = tuning.create_set(body.get("name"), str(body.get("copy_of") or ""))
        elif action == "load":
            set_id, left_out = tuning.import_set(body.get("content"))
        elif action == "rename":
            tuning.rename_set(set_id, body.get("name"))
        elif action == "clear":
            tuning.clear_set(set_id)
        elif action == "delete":
            tuning.delete_set(set_id)
            set_id = ""
        elif action == "use":
            tuning.use_set(str(body.get("world") or ""), set_id)
            set_id = str(body.get("show") or set_id)
        else:
            raise ValueError("Unknown action")
        return {"status": "ok", **tuning.public_payload(set_id), "left_out": left_out}
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def _open_data_folder(folder) -> bool:
    """Open the data directory in the system file manager. The path is not caller-chosen."""
    import os
    import subprocess
    import sys

    try:
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
            return True
        subprocess.Popen(["xdg-open", str(folder)])
        return True
    except OSError:
        return False


@router.get("/settings/data-folder")
def get_data_folder(request: Request):
    """Where saves, worlds, and keys live. Localhost only."""
    require_localhost(request)
    from engine.paths import data_root

    folder = data_root()
    folder.mkdir(parents=True, exist_ok=True)
    return {"path": str(folder)}


@router.post("/settings/data-folder/open")
def open_data_folder(request: Request):
    """Open that folder. Localhost only, and only the app data root."""
    require_localhost(request)
    from engine.paths import data_root

    folder = data_root()
    folder.mkdir(parents=True, exist_ok=True)
    return {"path": str(folder), "opened": _open_data_folder(folder)}

