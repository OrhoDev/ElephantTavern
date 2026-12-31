from __future__ import annotations

from contextlib import asynccontextmanager

import threading
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from api.routers import (
    authoring,
    backups,
    catalog,
    god,
    health,
    import_cards,
    import_chats,
    library,
    local_setup,
    pair,
    play,
    rules,
    session,
    settings,
    studio,
    tts,
    universe,
)
from api.pairing_gate import PairingMiddleware
from engine.keys import get_key, load_keys
from engine.paths import ensure_data_layout, frontend_dist_dir


def _check_key_configuration() -> None:
    api_keys = [
        get_key("ANTHROPIC_API_KEY"),
        get_key("OPENAI_API_KEY"),
        get_key("GROQ_API_KEY"),
    ]
    has_any_api = any(api_keys)
    from engine.local_state import local_ready

    if has_any_api:
        return
    if local_ready():
        print("INFO: Running in local-only mode (Ollama). No cloud API keys configured.")
        return
    print("\nWARNING: No API keys or local model ready.")
    print("   Open Settings > Models & Cost > API Keys to configure.\n")


def _run_startup() -> None:
    """Disk migrations + key probe — runs once when the API process starts."""
    ensure_data_layout()
    from engine.backups import before_the_data_is_opened

    before_the_data_is_opened()
    load_keys()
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
    try:
        from engine.demo_session import seed_demo_session_if_needed

        seed_demo_session_if_needed()
    except Exception as ex:
        print(f"[sessions] Demo seed skipped: {ex}")

    _check_key_configuration()

    try:
        from engine.library.bulk_import import repair_demo_techniques
        from engine.library_ops import ensure_library, run_library_migration

        ensure_library()
        run_library_migration()
        repair_demo_techniques()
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
    from engine.ollama_supervisor import resume_child

    threading.Thread(target=resume_child, name="resume-local-model", daemon=True).start()
    from engine.backups import start_daily_backups

    start_daily_backups()
    from engine import session_store
    from engine.sqlite_connect import hold_open, let_go

    hold_open(session_store.DB_PATH)
    yield
    let_go()
    try:
        from engine.ollama_supervisor import stop_child

        stop_child()
    except Exception:
        pass
    try:
        from engine.runtime_fetch import stop_kobold

        stop_kobold()
    except Exception:
        pass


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


_SPA_SKIP_PREFIXES = (
    "api/",
)


def _mount_frontend(app: FastAPI) -> None:
    """Serve production UI from frontend/dist when present (packaged / single-origin)."""
    dist = frontend_dist_dir()
    if not dist.is_dir() or not (dist / "index.html").is_file():
        return

    dist_resolved = dist.resolve()
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="frontend-assets")

    @app.get("/")
    async def spa_index():
        return FileResponse(dist / "index.html")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        # API / docs routes are registered earlier; this is a safety net for leftovers.
        lowered = full_path.lower()
        if full_path == "api" or any(
            lowered == p.rstrip("/") or lowered.startswith(p) for p in _SPA_SKIP_PREFIXES
        ):
            return Response(status_code=404)
        candidate = (dist / full_path).resolve()
        try:
            candidate.relative_to(dist_resolved)
        except ValueError:
            return FileResponse(dist / "index.html")
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")


def create_app() -> FastAPI:
    desktop = (os.environ.get("ELEPHANTTAVERN_DESKTOP") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    app = FastAPI(
        lifespan=lifespan,
        docs_url=None if desktop else "/docs",
        redoc_url=None if desktop else "/redoc",
        openapi_url=None if desktop else "/openapi.json",
    )

    app.add_middleware(PairingMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
            "http://localhost:8080",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "Authorization", "X-Requested-With", "X-ET-Pair-Token"],
    )

    app.include_router(health.router, prefix="/api")
    app.include_router(pair.router, prefix="/api")
    app.include_router(session.router, prefix="/api")
    app.include_router(play.router, prefix="/api")
    app.include_router(god.router, prefix="/api")
    app.include_router(catalog.router, prefix="/api")
    app.include_router(authoring.router, prefix="/api")
    app.include_router(import_cards.router, prefix="/api")
    app.include_router(import_chats.router, prefix="/api")
    app.include_router(rules.router, prefix="/api")
    app.include_router(universe.router, prefix="/api")
    app.include_router(library.router, prefix="/api")
    app.include_router(backups.router, prefix="/api")
    app.include_router(settings.router, prefix="/api")
    app.include_router(local_setup.router, prefix="/api")
    app.include_router(tts.router, prefix="/api")
    app.include_router(studio.router, prefix="/api/studio")

    _mount_frontend(app)

    return app
