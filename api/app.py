from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from starlette.middleware.base import BaseHTTPMiddleware

from api.routers import (
    authoring,
    catalog,
    health,
    import_cards,
    library,
    play,
    rules,
    session,
    settings,
    studio,
    universe,
)
from engine.keys import get_key, get_ollama_base_url, load_keys

load_keys()


def _check_key_configuration() -> None:
    api_keys = [
        get_key("ANTHROPIC_API_KEY"),
        get_key("OPENAI_API_KEY"),
        get_key("GROQ_API_KEY"),
    ]
    has_any_api = any(api_keys)
    has_ollama = bool(get_ollama_base_url())

    if not has_any_api and not has_ollama:
        print("\nWARNING: No API keys or Ollama URL configured.")
        print("   Open Settings > Models & Cost > API Keys to configure.\n")
    elif not has_any_api:
        print("INFO: Running in local-only mode (Ollama). No cloud API keys configured.")


def _run_startup() -> None:
    """Disk migrations + key probe — runs once when the API process starts."""
    try:
        from engine.db_migration import run_migration

        run_migration()
    except Exception as ex:
        print(f"[migration] Consolidation failed: {ex}")
    try:
        from engine.session_store import import_legacy_json_files

        n = import_legacy_json_files()
        if n:
            print(f"[sessions] Imported {n} legacy JSON save(s) into SQLite ({n} new row(s)).")
    except Exception as ex:
        print(f"[sessions] Legacy import skipped: {ex}")
    try:
        from engine.memory_store import _connect, ensure_memory_schema

        _mc = _connect()
        try:
            ensure_memory_schema(_mc)
        finally:
            _mc.close()
    except Exception as ex:
        print(f"[memory] schema init: {ex}")

    _check_key_configuration()

    try:
        from engine.library_ops import ensure_library, run_library_migration

        ensure_library()
        run_library_migration()
    except Exception as ex:
        print(f"[library] migration failed: {ex}")
    try:
        from engine.studio.library_manager import migrate_characters_to_library

        migrate_characters_to_library()
    except Exception as ex:
        print(f"[migration] Character migration failed: {ex}")
    try:
        from engine.character_storage import migrate_monolithic_if_needed

        out = migrate_monolithic_if_needed()
        if out.get("status") == "migrated":
            print(f"[migration] Character per-file layout: {out}")
    except Exception as ex:
        print(f"[migration] Character per-file migration failed: {ex}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _run_startup()
    yield


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            "connect-src 'self' http://127.0.0.1:8000 http://localhost:8000; "
            "font-src 'self' data:; "
            "frame-ancestors 'none'"
        )
        return response


def create_app() -> FastAPI:
    app = FastAPI(lifespan=lifespan)

    app.add_middleware(SecurityHeadersMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
            "http://localhost:8080",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
    )

    app.include_router(health.router, prefix="/api")
    app.include_router(session.router, prefix="/api")
    app.include_router(play.router, prefix="/api")
    app.include_router(catalog.router, prefix="/api")
    app.include_router(authoring.router, prefix="/api")
    app.include_router(import_cards.router, prefix="/api")
    app.include_router(rules.router, prefix="/api")
    app.include_router(universe.router, prefix="/api")
    app.include_router(library.router, prefix="/api")
    app.include_router(settings.router, prefix="/api")
    app.include_router(studio.router, prefix="/api/studio")

    return app
