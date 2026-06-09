from __future__ import annotations

from fastapi import FastAPI, HTTPException, File, Form, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from typing import Any, Dict, Optional, Union
from datetime import datetime
from pathlib import Path
import copy
import os
import sys
import json
import re
import random
import time
import traceback

import requests

# This module may run as api.py (file) or api package (__init__.py).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Ensure engine is in path
sys.path.append(str(_PROJECT_ROOT / "engine"))

from engine.keys import load_keys, get_key, get_ollama_base_url

load_keys()

from engine.state_manager import StateManager
from engine.session_store import coerce_session_world_slug
from engine.context import (
    create_context,
    save_session,
    load_session,
    list_sessions,
    delete_session,
    patch_session_metadata,
    export_session,
    import_session,
    get_active_character,
    ensure_user_character_label,
    _generate_session_id,
)
from engine.timeline_ops import (
    branch_label,
    find_anchor_entry,
    post_turn_snapshot_from_entry,
    rebuild_history_from_turn_log,
    truncate_event_log,
    truncate_turn_log,
    validate_rewind_target,
)
from engine.session_store import replace_session_turn_index
from engine.chat import process_turn
from engine.universe_manager import sync_character_progression, record_global_event, get_universe_state
from engine import authoring as world_authoring
from engine import authoring as world_authoring

app = FastAPI()


@app.on_event("startup")
def _migrate_legacy_saves_to_sqlite():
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


@app.on_event("startup")
def _check_keys_on_startup():
    _check_key_configuration()


@app.on_event("startup")
def _migrate_library():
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


# ── Security Headers Middleware ──────────────────────────────────────────────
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

app.add_middleware(SecurityHeadersMiddleware)

# ── CORS: Allow frontend dev servers to talk to backend ─────────────────────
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


# ── Input Sanitization Helpers ──────────────────────────────────────────────
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,127}$", re.IGNORECASE)
_SAFE_CHAR_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_\-. ]{0,127}$")
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB for portraits/covers


def _validate_world_slug(slug: str) -> str:
    """Validate and return a safe world slug, or raise 400."""
    s = (slug or "").strip().lower()
    if not s or not _SAFE_SLUG_RE.fullmatch(s):
        raise HTTPException(status_code=400, detail=f"Invalid world id: '{slug}'")
    return s


def _validate_char_id(cid: str) -> str:
    """Validate and return a safe char_id, or raise 400."""
    s = (cid or "").strip()
    if not s or not _SAFE_CHAR_ID_RE.fullmatch(s):
        raise HTTPException(status_code=400, detail=f"Invalid character id: '{cid}'")
    return s

# Global session — fine for single-player local use.
GAME_SESSION = {}
GLOBAL_STATUS = {"groq": "ACTIVE", "reset_time": ""}

def _probe_ollama(timeout_s: float = 1.0) -> bool:
    """Quick Ollama reachability check; never blocks longer than timeout_s."""
    try:
        from engine.keys import ollama_url
        r = requests.get(ollama_url("/api/tags"), timeout=(0.4, timeout_s))
        return bool(r.ok)
    except Exception:
        return False


def _form_bool(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


@app.get("/api/ping")
def api_ping() -> Dict[str, str]:
    """Instant liveness probe — no external calls. Use before /api/health on bootstrap."""
    return {"ok": "true"}


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    """
    Lightweight inference readiness: env API key presence + optional Groq override in session,
    and Ollama reachability (no LLM calls).
    """
    groq_env = bool(get_key("GROQ_API_KEY"))
    groq_sess = bool((str(GAME_SESSION.get("groq_api_key_override") or "").strip()))
    groq = groq_env or groq_sess

    openai = bool(get_key("OPENAI_API_KEY"))
    openrouter = bool((os.getenv("OPENROUTER_API_KEY") or "").strip())
    anthropic = bool(get_key("ANTHROPIC_API_KEY"))

    ollama = _probe_ollama(1.0)

    has_cloud = groq or openai or openrouter or anthropic
    has_any = has_cloud or ollama

    if not has_any:
        status = "no_backend"
        message = "No AI backend detected. Add an API key (e.g. Groq) or start Ollama on localhost:11434."
    elif has_cloud and ollama:
        status = "ok"
        message = "Cloud API key(s) configured; Ollama is reachable."
    elif has_cloud:
        status = "ok"
        message = "Cloud API key(s) configured."
    else:
        status = "degraded"
        message = "Groq key missing — using Ollama only."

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
    }


def _sync_ui_prefs_into_context() -> None:
    """Merge runtime UI inference prefs + optional API key override into active context."""
    ctx = GAME_SESSION.get("context")
    if not ctx:
        return
    base = dict(ctx.get("inference") or {})
    overlay = GAME_SESSION.get("inference")
    if overlay:
        base.update(overlay)
    ctx["inference"] = base
    if "groq_api_key_override" in GAME_SESSION:
        ctx["groq_api_key_override"] = GAME_SESSION["groq_api_key_override"]


def _default_session_prefs() -> Dict[str, Any]:
    return {
        "chapter_turns": 20,
        "weather": "",
        "temp": "",
        "narration_verbosity": "normal",
    }


def _play_prefs_from_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    ch = ctx.get("chrono") if isinstance(ctx.get("chrono"), dict) else {}
    sp = ctx.get("session_prefs") if isinstance(ctx.get("session_prefs"), dict) else {}
    return {
        "scene": str(ctx.get("scene") or ""),
        "chrono_enabled": bool(ch.get("enabled", True)),
        "minutes_per_turn": int(ch.get("minutes_per_turn", 5)),
        "day": int(ch.get("day", 1)),
        "minutes": int(ch.get("minutes", 0)),
        "start_weekday": int(ch.get("start_weekday", 0)) % 7,
        "chapter_turns": max(1, int(sp.get("chapter_turns", 20) or 20)),
        "weather": str(sp.get("weather") or ""),
        "temp": str(sp.get("temp") or ""),
        "narration_verbosity": str(sp.get("narration_verbosity") or "normal"),
        "response_length": str(ctx.get("response_length") or "medium"),
        "hp_color": str(sp.get("hp_color") or ""),
        "energy_color": str(sp.get("energy_color") or ""),
        "token_economy_preset": str((ctx.get("token_economy") or {}).get("preset") or "off"),
    }


def _apply_play_prefs_patch(ctx: Dict[str, Any], body: SessionPlayPrefsBody) -> None:
    if body.scene is not None:
        ctx["scene"] = str(body.scene).strip()
    ch = ctx.setdefault("chrono", {})
    if body.chrono_enabled is not None:
        ch["enabled"] = bool(body.chrono_enabled)
    if body.minutes_per_turn is not None:
        ch["minutes_per_turn"] = max(0, int(body.minutes_per_turn))
    if body.day is not None:
        ch["day"] = max(1, int(body.day))
    if body.minutes is not None:
        ch["minutes"] = max(0, min(24 * 60 - 1, int(body.minutes)))
    if body.start_weekday is not None:
        ch["start_weekday"] = int(body.start_weekday) % 7
    sp = ctx.setdefault("session_prefs", _default_session_prefs())
    if not isinstance(sp, dict):
        sp = _default_session_prefs()
        ctx["session_prefs"] = sp
    if body.chapter_turns is not None:
        sp["chapter_turns"] = max(1, min(500, int(body.chapter_turns)))
    if body.weather is not None:
        sp["weather"] = str(body.weather).strip()[:120]
    if body.temp is not None:
        sp["temp"] = str(body.temp).strip()[:40]
    if body.narration_verbosity is not None:
        v = str(body.narration_verbosity).strip().lower()
        if v in {"brief", "normal", "vivid"}:
            sp["narration_verbosity"] = v
            ctx["response_length"] = {"brief": "short", "normal": "medium", "vivid": "long"}.get(v, "medium")
    if body.hp_color is not None:
        sp["hp_color"] = str(body.hp_color).strip()[:20]
    if body.energy_color is not None:
        sp["energy_color"] = str(body.energy_color).strip()[:20]

_OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"


def _form_bool(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    """
    Lightweight inference readiness: env API key presence + optional Groq override in session,
    and Ollama reachability (no LLM calls).
    """
    groq_env = bool((os.getenv("GROQ_API_KEY") or "").strip())
    groq_sess = bool((str(GAME_SESSION.get("groq_api_key_override") or "").strip()))
    groq = groq_env or groq_sess

    openai = bool((os.getenv("OPENAI_API_KEY") or "").strip())
    openrouter = bool((os.getenv("OPENROUTER_API_KEY") or "").strip())
    anthropic = bool((os.getenv("ANTHROPIC_API_KEY") or "").strip())

    ollama = False
    try:
        r = requests.get(_OLLAMA_TAGS_URL, timeout=2.0)
        ollama = bool(r.ok)
    except Exception:
        ollama = False

    has_cloud = groq or openai or openrouter or anthropic
    has_any = has_cloud or ollama

    if not has_any:
        status = "no_backend"
        message = "No AI backend detected. Add an API key (e.g. Groq) or start Ollama on localhost:11434."
    elif has_cloud and ollama:
        status = "ok"
        message = "Cloud API key(s) configured; Ollama is reachable."
    elif has_cloud:
        status = "ok"
        message = "Cloud API key(s) configured."
    else:
        status = "degraded"
        message = "Groq key missing — using Ollama only."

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
    }



def _sync_ui_prefs_into_context() -> None:
    """Merge runtime UI inference prefs + optional API key override into active context."""
    ctx = GAME_SESSION.get("context")
    if not ctx:
        return
    base = dict(ctx.get("inference") or {})
    overlay = GAME_SESSION.get("inference")
    if overlay:
        base.update(overlay)
    ctx["inference"] = base
    if "groq_api_key_override" in GAME_SESSION:
        ctx["groq_api_key_override"] = GAME_SESSION["groq_api_key_override"]

class InitRequest(BaseModel):
    world: str = "jjk"
    mode: str = "api"
    characters: list[str]
    user_character: str
    scene: str
    session_label: Optional[str] = None
    # off | moderate | aggressive — saves prompt tokens (see system_runtime.token_economy in config)
    token_economy_preset: Optional[str] = None
    use_inventory: Optional[bool] = None
    # Explicit feature toggles for session mechanics.
    systems: Optional[Dict[str, bool]] = None
    # Strip RAG / dialogue bank / heavy world rules for 1:1 persona-focused runs
    persona_only: Optional[bool] = None
    # Optional persona to seed into semantic memory.
    persona_id: Optional[str] = None
    # Standalone sessions do not load authored world rules.
    standalone: Optional[bool] = False
    # Dedicated direct-message mode against one target character.
    chat_mode: Optional[str] = None
    target_character_id: Optional[str] = None
    target_world_id: Optional[str] = None
    # off | moderate | aggressive — saves prompt tokens (see system_runtime.token_economy in config)
    token_economy_preset: Optional[str] = None
    # balanced | romance | slice | tactical
    rp_style: Optional[str] = "balanced"
    use_inventory: Optional[bool] = None
    # Strip RAG / dialogue bank / heavy world rules for 1:1 persona-focused runs
    persona_only: Optional[bool] = None
    # Optional persona to seed into semantic memory.
    persona_id: Optional[str] = None
    # Standalone sessions do not load authored world rules.
    standalone: Optional[bool] = False
    # Dedicated direct-message mode against one target character.
    chat_mode: Optional[str] = None
    target_character_id: Optional[str] = None
    target_world_id: Optional[str] = None

class TurnRequest(BaseModel):
    user_input: str


class TurnRegenerateRequest(BaseModel):
    turn: Optional[int] = None
    """When set, regenerate using this prompt instead of the persisted one (edit + regen flow)."""

    user_input: Optional[str] = None


class TurnPatchLatestRequest(BaseModel):
    """Patch the latest non-command turn — optional user prompt and/or AI panels (truth for save + prompt history)."""

    user_input: Optional[str] = None
    panels: Optional[List[Dict[str, Any]]] = None


class TurnDraftSelectRequest(BaseModel):
    draft_index: int
    turn: Optional[int] = None


class CharacterPatchBody(BaseModel):
    """Direct edits to simulation truth (HP/CE/presence)."""

    name: str
    hp: Optional[int] = None
    max_hp: Optional[int] = None
    energy: Optional[int] = None
    max_energy: Optional[int] = None
    present: Optional[bool] = None
    stats_patch: Optional[Dict[str, int]] = None


class ImportTextBody(BaseModel):
    description: str
    world_id: str
    char_id: Optional[str] = None


class ImportPlaintextBody(BaseModel):
    text: str
    world_id: Optional[str] = "standalone"


class InferencePrefsBody(BaseModel):
    narration_temperature: Optional[float] = None
    decision_temperature: Optional[float] = None
    failure_temperature: Optional[float] = None
    top_p: Optional[float] = None
    model: Optional[str] = None


class SessionUIPrefsBody(BaseModel):
    inference: Optional[InferencePrefsBody] = None
    groq_api_key: Optional[str] = None


class TurnRegenerateRequest(BaseModel):
    turn: Optional[int] = None
    """When set, regenerate using this prompt instead of the persisted one (edit + regen flow)."""

    user_input: Optional[str] = None


class TurnPatchLatestRequest(BaseModel):
    """Patch the latest non-command turn — optional user prompt and/or AI panels (truth for save + prompt history)."""

    user_input: Optional[str] = None
    panels: Optional[List[Dict[str, Any]]] = None


class TurnDraftSelectRequest(BaseModel):
    draft_index: int
    turn: Optional[int] = None


class CharacterPatchBody(BaseModel):
    """Direct edits to simulation truth (HP/CE/presence)."""

    name: str
    hp: Optional[int] = None
    max_hp: Optional[int] = None
    energy: Optional[int] = None
    max_energy: Optional[int] = None
    present: Optional[bool] = None
    stats_patch: Optional[Dict[str, int]] = None


class ImportTextBody(BaseModel):
    description: str
    world_id: str
    char_id: Optional[str] = None


class ImportPlaintextBody(BaseModel):
    text: str
    world_id: Optional[str] = "standalone"


class InferencePrefsBody(BaseModel):
    narration_temperature: Optional[float] = None
    decision_temperature: Optional[float] = None
    failure_temperature: Optional[float] = None
    top_p: Optional[float] = None
    model: Optional[str] = None


class SessionUIPrefsBody(BaseModel):
    inference: Optional[InferencePrefsBody] = None
    groq_api_key: Optional[str] = None


class SessionPlayPrefsBody(BaseModel):
    scene: Optional[str] = None
    chrono_enabled: Optional[bool] = None
    minutes_per_turn: Optional[int] = None
    chapter_turns: Optional[int] = None
    day: Optional[int] = None
    minutes: Optional[int] = None
    start_weekday: Optional[int] = None
    weather: Optional[str] = None
    temp: Optional[str] = None
    narration_verbosity: Optional[str] = None  # brief | normal | vivid
    hp_color: Optional[str] = None
    energy_color: Optional[str] = None
    token_economy_preset: Optional[str] = None  # off | moderate | aggressive


def _apply_play_prefs_patch(ctx: Dict[str, Any], body: SessionPlayPrefsBody) -> None:
    if body.scene is not None:
        ctx["scene"] = str(body.scene).strip()
    ch = ctx.setdefault("chrono", {})
    if body.chrono_enabled is not None:
        ch["enabled"] = bool(body.chrono_enabled)
    if body.minutes_per_turn is not None:
        ch["minutes_per_turn"] = max(0, int(body.minutes_per_turn))
    if body.day is not None:
        ch["day"] = max(1, int(body.day))
    if body.minutes is not None:
        ch["minutes"] = max(0, min(24 * 60 - 1, int(body.minutes)))
    if body.start_weekday is not None:
        ch["start_weekday"] = int(body.start_weekday) % 7
    sp = ctx.setdefault("session_prefs", _default_session_prefs())
    if not isinstance(sp, dict):
        sp = _default_session_prefs()
        ctx["session_prefs"] = sp
    if body.chapter_turns is not None:
        sp["chapter_turns"] = max(1, min(500, int(body.chapter_turns)))
    if body.weather is not None:
        sp["weather"] = str(body.weather).strip()[:120]
    if body.temp is not None:
        sp["temp"] = str(body.temp).strip()[:40]
    if body.narration_verbosity is not None:
        v = str(body.narration_verbosity).strip().lower()
        if v in {"brief", "normal", "vivid"}:
            sp["narration_verbosity"] = v
            ctx["response_length"] = {"brief": "short", "normal": "medium", "vivid": "long"}.get(v, "medium")


class RuleCreatePayload(BaseModel):
    scope: str
    scope_id: int
    rule_text: str


class RuleEditPayload(BaseModel):
    rule_text: str


class SaveRequest(BaseModel):
    label: Optional[str] = None

class LoadRequest(BaseModel):
    session_id: str


class SessionPatchBody(BaseModel):
    """Partial update for a saved session (metadata only)."""

    label: str


class TimelineTurnBody(BaseModel):
    """Rewind or branch at an engine turn number (inclusive keep)."""

    turn: int
    label: Optional[str] = None


class SessionPatchBody(BaseModel):
    """Partial update for a saved session (metadata only)."""

    label: str


class AuthoringCreateWorld(BaseModel):
    world_slug: str
    display_name: str
    system_directive: str = ""
    narrator_style: str = ""
    setting_blob: str = ""
    world_json_key: str = "setting"
    magic_system_label: str = "special ability"
    ultimate_label: str = "ultimate move"
    health_label: str = "HP"
    resource_label: str = "Stamina"
    include_second_resource: bool = True
    overwrite: bool = False


class AuthoringCharacterBody(BaseModel):
    world: str
    name: str
    slug: Optional[str] = None
    portrait: Optional[str] = None
    age: Optional[Any] = None
    gender: Optional[str] = None
    height: Optional[str] = None
    species: Optional[str] = None
    eye_color: Optional[str] = None
    fav_food: Optional[str] = None
    appearance: Optional[str] = None
    personality: Optional[str] = None
    psychology_and_rp: Optional[str] = None
    speech_style: Optional[str] = None
    combat_behavior: Optional[str] = None
    activity_style: Optional[str] = None
    goals: Optional[str] = None
    enemies: Optional[str] = None
    relationships: Optional[str] = None
    conditions: Optional[str] = None
    base_techniques: Optional[str] = None
    unlocked_techniques: Optional[str] = None
    form: Optional[str] = None
    dialogue_templates: Optional[str] = None


class AuthoringTechniquesBody(BaseModel):
    world: str
    text: str
    replace: bool = False


class StudioAnalystCharacterBody(BaseModel):
    seed: str = ""
    world_id: Optional[str] = None
    schema_fields: List[str] = []


class StudioAnalystWorldBody(BaseModel):
    seed: str = ""
    world_id: str


class StudioWorldConfigBody(BaseModel):
    world_id: str
    mechanics: bool = False
    lore: bool = False


class StudioWorldSchemaBody(BaseModel):
    world_id: str
    character_schema: List[Dict[str, Any]] = []


class StudioWorldTechniquesBody(BaseModel):
    world_id: str
    techniques: Dict[str, Any] = {}


class StudioWorldSaveBody(BaseModel):
    world_id: str
    lore_chunks: List[str] = []
    name: Optional[str] = None
    intro_message: Optional[str] = None
    intro_message: Optional[str] = None


class StudioWorldTrackMetaBody(BaseModel):
    world_id: str
    filename: str
    mood_tags: List[str] = []


class StudioCharacterSaveBody(BaseModel):
    world_id: str
    char_key: str
    character: Dict[str, Any]
    persist_semantic: bool = True
    is_override: bool = False

class StudioCharacterUnlinkBody(BaseModel):
    world_id: str
    char_key: str


class StudioCharacterStandaloneCloneBody(BaseModel):
    world_id: str
    char_key: str


class StudioCharacterDeleteBody(BaseModel):
    world_id: str
    char_key: str


class StudioWorldDeleteBody(BaseModel):
    world_id: str


_TURN_DRAFT_FIELDS = (
    "scene",
    "panels",
    "narration_text",
    "characters",
    "world_state",
    "music_mood",
    "api_status",
    "tokens",
    "turn_count",
    "event_log",
    "diagnostics",
    "chrono",
    "global_inventory",
)


def _draft_payload_from_turn_data(turn_data: Dict[str, Any]) -> Dict[str, Any]:
    return {k: copy.deepcopy(turn_data.get(k)) for k in _TURN_DRAFT_FIELDS}


def _active_draft_from_entry(turn_entry: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], int]:
    drafts = turn_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        return None, 0
    idx = int(turn_entry.get("active_draft_index") or 0)
    if idx < 0:
        idx = 0
    if idx >= len(drafts):
        idx = len(drafts) - 1
    turn_entry["active_draft_index"] = idx
    return drafts[idx], idx


def _sync_turn_entry_active_fields(turn_entry: Dict[str, Any]) -> None:
    active_draft, _idx = _active_draft_from_entry(turn_entry)
    if not active_draft:
        return
    for field in _TURN_DRAFT_FIELDS:
        turn_entry[field] = copy.deepcopy(active_draft.get(field))


def _build_runtime_snapshot(
    *,
    turn_no: int,
    user_input: str,
    pre_context: Dict[str, Any],
    draft_contexts: list[Dict[str, Any]],
    degraded: bool = False,
) -> Dict[str, Any]:
    return {
        "turn": int(turn_no),
        "user_input": str(user_input or ""),
        "pre_context": _context_for_runtime_snapshot(pre_context),
        "draft_contexts": [_context_for_runtime_snapshot(c) for c in draft_contexts if isinstance(c, dict)],
        "degraded": bool(degraded),
    }


def _assistant_plain_from_panels(panels: Any) -> str:
    """Serialize panel list into a single string suitable for <history> tail repair."""
    lines: list[str] = []
    if not isinstance(panels, list):
        return ""
    for p in panels:
        if not isinstance(p, dict):
            continue
        t = str(p.get("type") or "")
        txt = str(p.get("text") or "").strip()
        if t == "user_action":
            continue
        if not txt and t not in ("system", "sys_event"):
            continue
        if t == "dialogue":
            sp = str(p.get("speaker") or "NPC").strip()
            lines.append(f'{sp}: "{txt}"')
        elif t == "thought":
            sp = str(p.get("speaker") or "").strip()
            if sp:
                lines.append(f"{sp}: '{txt}'")
            else:
                lines.append(f"'{txt}'")
        elif t in ("narration", "explanation"):
            lines.append(txt)
        elif t in ("impact", "exclamation"):
            lines.append(txt)
        elif t in ("system", "sys_event"):
            lines.append(f"[system] {txt}")
    return "\n\n".join(lines)


def _sanitize_turn_log_for_persistence(turn_log: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    sanitized: list[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        clean = copy.deepcopy(entry)
        clean.pop("_runtime", None)
        sanitized.append(clean)
    return sanitized


def _context_has_valid_state_manager(ctx: Dict[str, Any]) -> bool:
    if not isinstance(ctx, dict):
        return False
    sm = ctx.get("state_manager")
    return sm is not None and hasattr(sm, "config")


def _deepcopy_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep-copy a play context and attach a fresh StateManager.

    ``state_manager`` embeds in-memory SQLite FTS handles (NCE + techniques)
    that cannot be pickled or ``copy.deepcopy``'d — strip before copy, then
    rehydrate from ``_rehydrate_world`` (or live session / default).
    """
    if not isinstance(ctx, dict):
        return {}
    sm = ctx.get("state_manager")
    world_name = None
    if sm is not None:
        if hasattr(sm, "world_name"):
            world_name = str(getattr(sm, "world_name", "") or "").strip() or None
        elif isinstance(sm, str) and sm.strip():
            world_name = sm.strip()
    standalone = bool(ctx.get("standalone"))
    hint = ctx.get("_rehydrate_world")
    if not world_name and isinstance(hint, str) and hint.strip():
        world_name = hint.strip()
    stripped = {k: v for k, v in ctx.items() if k != "state_manager"}
    cloned = copy.deepcopy(stripped)
    if world_name:
        cloned["_rehydrate_world"] = world_name
    out = _rehydrate_runtime_context(cloned)
    if standalone and out.get("state_manager") is not None:
        out["standalone"] = True
        out["state_manager"].world_rules = {}
    return out


def _context_for_runtime_snapshot(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Persistable context slice for turn runtime (no live sqlite handles)."""
    if not isinstance(ctx, dict):
        return {}
    sm = ctx.get("state_manager")
    world_name = "jjk"
    if sm is not None and hasattr(sm, "world_name") and str(sm.world_name or "").strip():
        world_name = str(sm.world_name).strip()
    elif isinstance(ctx.get("_rehydrate_world"), str) and ctx["_rehydrate_world"].strip():
        world_name = ctx["_rehydrate_world"].strip()
    stripped = {k: v for k, v in ctx.items() if k != "state_manager"}
    out = copy.deepcopy(stripped)
    out["_rehydrate_world"] = world_name
    return out


def _clone_runtime_dict(runtime: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a turn runtime blob without deep-copying sqlite-backed state managers."""
    if not isinstance(runtime, dict):
        return {}
    return {
        "turn": int(runtime.get("turn") or 0),
        "user_input": str(runtime.get("user_input") or ""),
        "pre_context": _context_for_runtime_snapshot(runtime.get("pre_context") or {}),
        "draft_contexts": [
            _context_for_runtime_snapshot(c)
            for c in (runtime.get("draft_contexts") or [])
            if isinstance(c, dict)
        ],
        "degraded": bool(runtime.get("degraded")),
    }


def _rehydrate_runtime_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(ctx, dict):
        ctx = {}
    if _context_has_valid_state_manager(ctx):
        return ctx

    world_name = None
    hint = ctx.pop("_rehydrate_world", None)
    if isinstance(hint, str) and hint.strip():
        world_name = hint.strip()

    candidate = ctx.get("state_manager")
    if not world_name and hasattr(candidate, "world_name"):
        world_name = candidate.world_name
    elif not world_name and isinstance(candidate, str) and candidate.strip():
        world_name = candidate.strip()

    live_ctx = GAME_SESSION.get("context")
    if not world_name and isinstance(live_ctx, dict):
        live_sm = live_ctx.get("state_manager")
        if hasattr(live_sm, "world_name"):
            world_name = live_sm.world_name

    if not world_name:
        world_name = "jjk"

    state = StateManager(world_name=str(world_name))
    if bool(ctx.get("standalone")):
        state.world_rules = {}
    ctx["state_manager"] = state
    return ctx


def _runtime_is_usable(runtime: Dict[str, Any]) -> bool:
    if not isinstance(runtime, dict):
        return False
    pre_ctx = runtime.get("pre_context")
    draft_ctxs = runtime.get("draft_contexts")
    if not isinstance(pre_ctx, dict) or not isinstance(draft_ctxs, list) or not draft_ctxs:
        return False
    if not _context_has_valid_state_manager(pre_ctx):
        return False
    for c in draft_ctxs:
        if not isinstance(c, dict) or not _context_has_valid_state_manager(c):
            return False
    return True


def _coerce_latest_runtime(latest_entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    latest_turn_no = int(latest_entry.get("turn") or 0)
    runtime = GAME_SESSION.get("latest_turn_runtime")
    if isinstance(runtime, dict) and int(runtime.get("turn") or -1) == latest_turn_no and _runtime_is_usable(runtime):
        return runtime

    entry_runtime = latest_entry.get("_runtime")
    if isinstance(entry_runtime, dict) and int(entry_runtime.get("turn") or -1) == latest_turn_no:
        cloned = _build_runtime_snapshot(
            turn_no=latest_turn_no,
            user_input=str(entry_runtime.get("user_input") or latest_entry.get("user_input") or ""),
            pre_context=entry_runtime.get("pre_context") if isinstance(entry_runtime.get("pre_context"), dict) else {},
            draft_contexts=entry_runtime.get("draft_contexts") if isinstance(entry_runtime.get("draft_contexts"), list) else [],
            degraded=bool(entry_runtime.get("degraded")),
        )
        if isinstance(cloned.get("pre_context"), dict):
            cloned["pre_context"] = _rehydrate_runtime_context(cloned["pre_context"])
        if isinstance(cloned.get("draft_contexts"), list):
            cloned["draft_contexts"] = [
                _rehydrate_runtime_context(dc)
                for dc in cloned["draft_contexts"]
                if isinstance(dc, dict)
            ]
        if _runtime_is_usable(cloned):
            GAME_SESSION["latest_turn_runtime"] = cloned
            return cloned

    drafts = latest_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        return None

    # Backward-compat fallback for old sessions saved before runtime snapshots existed.
    # We duplicate current context for all draft slots so draft navigation/regenerate can still function.
    current_ctx = _deepcopy_context(GAME_SESSION.get("context") or {})
    fallback = _build_runtime_snapshot(
        turn_no=latest_turn_no,
        user_input=str(latest_entry.get("user_input") or ""),
        pre_context=current_ctx,
        draft_contexts=[_context_for_runtime_snapshot(current_ctx) for _ in range(len(drafts))],
        degraded=True,
    )
    latest_entry["_runtime"] = _clone_runtime_dict(fallback)
    GAME_SESSION["latest_turn_runtime"] = fallback
    return fallback


def _public_turn_payload(turn_entry: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(turn_entry)
    out.pop("_runtime", None)
    _sync_turn_entry_active_fields(out)
    drafts = out.get("drafts")
    if isinstance(drafts, list):
        out["drafts"] = [
            {k: copy.deepcopy(d.get(k)) for k in _TURN_DRAFT_FIELDS}
            for d in drafts
            if isinstance(d, dict)
        ]
        out["draft_count"] = len(out["drafts"])
    else:
        out["draft_count"] = 0
    return out


def _autosave_game_session_turn_log() -> Optional[str]:
    try:
        ctx = GAME_SESSION["context"]
    except KeyError:
        return None
    try:
        prev_mem = ctx.get("memory_session_id")
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        if prev_mem and sid and str(prev_mem) != str(sid):
            try:
                from engine.memory_store import rebind_session_memory

                rebind_session_memory(str(prev_mem), str(sid))
            except Exception as ex:
                print(f"[memory] rebind: {ex}")
        ctx["memory_session_id"] = sid
        return sid
    except Exception as ex:
        print(f"[API] Auto-save error: {ex}")
        print(traceback.format_exc())
        return None


@app.post("/api/reset")
def reset_game():
    """Wipe the current session so the frontend can start fresh."""
    GAME_SESSION.clear()
    return {"status": "reset"}


@app.post("/api/park")
def park_game():
    """
    Persist the live session to disk, then clear in-memory GAME_SESSION.
    Used when leaving play for Home without discarding progress.
    """
    if "context" not in GAME_SESSION:
        return {"status": "no_session", "session_id": None}
    sid = _autosave_game_session_turn_log()
    GAME_SESSION.clear()
    return {"status": "parked", "session_id": sid}


def _inject_persona_bootstrap(context: Dict[str, Any], persona: Dict[str, Any]) -> None:
    """Persist persona facts into typed memory stores at session start."""
    sid = str(context.get("memory_session_id") or "").strip()
    if not sid:
        return
    turn_number = int(context.get("turn_count") or 0)
    name = str(persona.get("name") or "").strip()
    background = str(persona.get("background") or "").strip()
    personality = str(persona.get("personality") or "").strip()
    appearance = str(persona.get("appearance") or "").strip()
    keywords = "source:persona"
    try:
        from engine.memory_store import insert_episodic, insert_semantic
    except Exception:
        return

    semantic_rows = [
        ("User", "name", name),
        ("User", "background", background),
        ("User", "personality", personality),
        ("User", "appearance", appearance),
    ]
    for subj, pred, obj in semantic_rows:
        if not obj:
            continue
        try:
            insert_semantic(sid, subj, pred, obj, turn_number, keywords=keywords)
        except Exception as ex:
            print(f"[persona] semantic bootstrap skipped: {ex}")

    if name:
        bg_sentence = background.split(".", 1)[0].strip()
        if bg_sentence and not bg_sentence.endswith("."):
            bg_sentence = f"{bg_sentence}."
        note = f"Session started with persona: {name}."
        if bg_sentence:
            note = f"{note} {bg_sentence}"
        try:
            insert_episodic(sid, note, turn_number, keywords=keywords)
        except Exception as ex:
            print(f"[persona] episodic bootstrap skipped: {ex}")


def _inject_persona_bootstrap(context: Dict[str, Any], persona: Dict[str, Any]) -> None:
    """Persist persona facts into typed memory stores at session start."""
    sid = str(context.get("memory_session_id") or "").strip()
    if not sid:
        return
    turn_number = int(context.get("turn_count") or 0)
    name = str(persona.get("name") or "").strip()
    background = str(persona.get("background") or "").strip()
    personality = str(persona.get("personality") or "").strip()
    appearance = str(persona.get("appearance") or "").strip()
    keywords = "source:persona"
    try:
        from engine.memory_store import insert_episodic, insert_semantic
    except Exception:
        return

    semantic_rows = [
        ("User", "name", name),
        ("User", "background", background),
        ("User", "personality", personality),
        ("User", "appearance", appearance),
    ]
    for subj, pred, obj in semantic_rows:
        if not obj:
            continue
        try:
            insert_semantic(sid, subj, pred, obj, turn_number, keywords=keywords)
        except Exception as ex:
            print(f"[persona] semantic bootstrap skipped: {ex}")

    if name:
        bg_sentence = background.split(".", 1)[0].strip()
        if bg_sentence and not bg_sentence.endswith("."):
            bg_sentence = f"{bg_sentence}."
        note = f"Session started with persona: {name}."
        if bg_sentence:
            note = f"{note} {bg_sentence}"
        try:
            insert_episodic(sid, note, turn_number, keywords=keywords)
        except Exception as ex:
            print(f"[persona] episodic bootstrap skipped: {ex}")


def _runtime_char_record_ready(ch: Any) -> bool:
    """True when a character dict has real card data (not a worlds/*/characters.json stub)."""
    if not isinstance(ch, dict) or not ch:
        return False
    return bool(
        str(ch.get("name") or "").strip()
        or str(ch.get("character_id") or "").strip()
        or str(ch.get("char_key") or "").strip()
        or ch.get("state")
        or ch.get("appearance")
        or ch.get("combat_profile")
        or ch.get("base_techniques")
    )


def _materialize_character_from_library(state: StateManager, token: str) -> Optional[Dict[str, Any]]:
    """Load a full card from library/characters.json and seed runtime state."""
    t = str(token or "").strip().lower()
    if not t:
        return None
    try:
        from engine.studio.library_manager import load_character

        world = str(getattr(state, "world_name", "") or "").strip().lower()
        loaded = load_character(world, t) or load_character("standalone", t)
    except Exception:
        return None
    if not isinstance(loaded, dict) or not loaded:
        return None
    seeded = dict(loaded)
    cid = str(seeded.get("character_id") or seeded.get("char_key") or t).strip().lower()
    seeded["character_id"] = cid
    seeded.setdefault("char_key", cid)
    if not str(seeded.get("name") or "").strip():
        seeded["name"] = t.replace("_", " ").title()
    state.characters[cid] = seeded
    hydrated = state.get_character(cid)
    return hydrated if _runtime_char_record_ready(hydrated) else seeded


def _ensure_runtime_user_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    user_character_id: str,
    persona_character: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Guarantee the player character exists in runtime roster/context.
    Fixes sessions where user_character is a persona id not present in world stubs.
    """
    user_id = str(user_character_id or "").strip().lower()
    if not user_id:
        return

    user_char_data = _resolve_runtime_character_token(state, user_id)
    if user_char_data is None and isinstance(persona_character, dict):
        # Inject persona into runtime state map so state.get_character can initialize
        # stats/cooldowns/inventory with world config rules.
        seeded = dict(persona_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = user_id.replace("_", " ").title()
        seeded["character_id"] = user_id
        state.characters[user_id] = seeded
        user_char_data = state.get_character(user_id)

    if user_char_data is not None and user_char_data not in active_chars:
        active_chars.append(user_char_data)


def _resolve_runtime_character_token(state: StateManager, token: str) -> Optional[Dict[str, Any]]:
    """
    Resolve a character from any common token form:
    - canonical key / character_id / char_key
    - exact display name
    - loose contains match
    Worlds like jjk keep empty {} stubs in characters.json; those must hydrate from library.
    """
    t = str(token or "").strip().lower()
    if not t:
        return None

    lib_char = _materialize_character_from_library(state, t)
    if lib_char is not None:
        return lib_char

    ch = state.get_character(t)
    if _runtime_char_record_ready(ch):
        return ch

    chars = getattr(state, "characters", {}) or {}
    for k, v in chars.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("character_id") or v.get("char_key") or "").strip().lower()
        nm = str(v.get("name") or "").strip().lower()
        rk = str(k or "").strip().lower()
        if t in {cid, nm, rk}:
            resolved = state.get_character(rk)
            if _runtime_char_record_ready(resolved):
                return resolved
            return _materialize_character_from_library(state, rk)
    for k, v in chars.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("character_id") or v.get("char_key") or "").strip().lower()
        nm = str(v.get("name") or "").strip().lower()
        rk = str(k or "").strip().lower()
        if (cid and t in cid) or (nm and t in nm):
            resolved = state.get_character(rk)
            if _runtime_char_record_ready(resolved):
                return resolved
            return _materialize_character_from_library(state, rk)
    return None


def _inject_runtime_npc_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    npc_id: str,
    npc_character: Optional[Dict[str, Any]] = None,
) -> None:
    """Ensure direct-message target exists as an active NPC in runtime roster."""
    nid = str(npc_id or "").strip().lower()
    if not nid:
        return
    npc_data = _resolve_runtime_character_token(state, nid)
    if npc_data is None and isinstance(npc_character, dict):
        seeded = dict(npc_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = nid.replace("_", " ").title()
        seeded["character_id"] = nid
        state.characters[nid] = seeded
        npc_data = state.get_character(nid)
        if npc_data is None:
            # Last-resort runtime fallback: bypass StateManager lookup and attach directly.
            seeded.setdefault("state", {})
            seeded["state"].setdefault("stats", {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100})
            seeded["state"].setdefault("cooldowns", {})
            npc_data = seeded
    if npc_data is not None and npc_data not in active_chars:
        active_chars.append(npc_data)


def _derive_bootstrap_messages(
    *,
    state: StateManager,
    standalone_mode: bool,
    is_character_dm: bool,
    target_seed: Optional[Dict[str, Any]],
) -> Dict[str, str]:
    """
    Compute optional startup messages shown before the first user action.
    - world intro_message: world.json top-level key
    - character first message: first_message / first_mes
    """
    out = {"world_intro": "", "character_first_message": "", "character_first_speaker": ""}
    try:
        if not standalone_mode:
            wr = getattr(state, "world_rules", {}) or {}
            wi = str(wr.get("intro_message") or "").strip()
            if wi:
                out["world_intro"] = wi
    except Exception:
        pass

    if is_character_dm and isinstance(target_seed, dict):
        first = str(target_seed.get("first_message") or target_seed.get("first_mes") or "").strip()
        if first:
            out["character_first_message"] = first
            out["character_first_speaker"] = str(target_seed.get("name") or target_seed.get("character_id") or "Character").strip()
    return out


def _inject_runtime_npc_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    npc_id: str,
    npc_character: Optional[Dict[str, Any]] = None,
) -> None:
    """Ensure direct-message target exists as an active NPC in runtime roster."""
    nid = str(npc_id or "").strip().lower()
    if not nid:
        return
    npc_data = state.get_character(nid)
    if npc_data is None and isinstance(npc_character, dict):
        seeded = dict(npc_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = nid.replace("_", " ").title()
        seeded["character_id"] = nid
        state.characters[nid] = seeded
        npc_data = state.get_character(nid)
        if npc_data is None:
            # Last-resort runtime fallback: bypass StateManager lookup and attach directly.
            seeded.setdefault("state", {})
            seeded["state"].setdefault("stats", {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100})
            seeded["state"].setdefault("cooldowns", {})
            npc_data = seeded
    if npc_data and npc_data not in active_chars:
        active_chars.append(npc_data)


def _derive_bootstrap_messages(
    *,
    state: StateManager,
    standalone_mode: bool,
    is_character_dm: bool,
    target_seed: Optional[Dict[str, Any]],
) -> Dict[str, str]:
    """
    Compute optional startup messages shown before the first user action.
    - world intro_message: world.json top-level key
    - character first message: first_message / first_mes
    """
    out = {"world_intro": "", "character_first_message": "", "character_first_speaker": ""}
    try:
        if not standalone_mode:
            wr = getattr(state, "world_rules", {}) or {}
            wi = str(wr.get("intro_message") or "").strip()
            if wi:
                out["world_intro"] = wi
    except Exception:
        pass

    if is_character_dm and isinstance(target_seed, dict):
        first = str(target_seed.get("first_message") or target_seed.get("first_mes") or "").strip()
        if first:
            out["character_first_message"] = first
            out["character_first_speaker"] = str(target_seed.get("name") or target_seed.get("character_id") or "Character").strip()
    return out


def _world_label_for_session(state: Any, world_slug: str) -> str:
    """Short world label for saved session titles (e.g. jjk → JJK)."""
    slug = str(world_slug or "").strip().lower()
    if not slug or slug == "standalone":
        return "Standalone"
    cfg = getattr(state, "config", None) or {}
    if isinstance(cfg, dict):
        long_name = str(cfg.get("world_name") or "").strip()
    else:
        long_name = ""
    if slug == "jjk":
        return "JJK"
    if long_name:
        return long_name
    if len(slug) <= 6:
        return slug.upper()
    return slug.replace("_", " ").title()


def _character_display_name(active_chars: list, token: str) -> str:
    """Resolve roster id/slug to the character's display name."""
    t = str(token or "").strip().lower()
    if not t:
        return "Character"
    for c in active_chars or []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("character_id") or c.get("char_key") or "").strip().lower()
        nm = str(c.get("name") or "").strip()
        if cid and cid == t:
            return nm or t.replace("_", " ").title()
        if nm and nm.lower() == t:
            return nm
    return t.replace("_", " ").title()


def _default_session_label_for_init(
    req: "InitRequest",
    active_chars: list,
    *,
    is_character_dm: bool,
    target_seed: Optional[dict],
    target_char_id: str,
) -> str:
    custom = (req.session_label or "").strip()
    if custom:
        return custom
    if is_character_dm:
        if isinstance(target_seed, dict):
            nm = str(target_seed.get("name") or "").strip()
            if nm:
                return nm
        return _character_display_name(active_chars, target_char_id)
    pc = _character_display_name(active_chars, req.user_character)
    world_slug = str(req.world or "").strip().lower() or "standalone"
    try:
        from engine.state_manager import StateManager

        wl = _world_label_for_session(StateManager(world_slug), world_slug)
    except Exception:
        wl = _world_label_for_session(None, world_slug)
    return f"{wl}: {pc}"


@app.post("/api/init")
def init_game(req: InitRequest):
    dm_mode = str(req.chat_mode or "").strip().lower()
    is_character_dm = dm_mode == "character_dm"
    standalone_mode = bool(req.standalone) and not is_character_dm
    target_world = (req.world or "standalone").strip().lower() or "standalone"

    sandbox_world_id = ""
    source_world_id = ""
    target_char_id = ""
    target_seed: Optional[Dict[str, Any]] = None
    target_name = ""

    if is_character_dm:
        target_char_id = str(req.target_character_id or "").strip().lower()
        if not target_char_id:
            raise HTTPException(status_code=400, detail="target_character_id is required for character_dm")
        source_world_id = (
            str(req.target_world_id or req.world or "standalone").strip().lower()
            or "standalone"
        )
        try:
            from engine.dm_sandbox import provision_dm_sandbox

            provision = provision_dm_sandbox(source_world_id, target_char_id)
        except (ValueError, FileNotFoundError) as ex:
            raise HTTPException(status_code=404, detail=str(ex))
        sandbox_world_id = str(provision["world_id"])
        target_char_id = str(provision["char_key"])
        target_name = str(provision.get("target_name") or "")
        target_world = sandbox_world_id
    elif standalone_mode:
        target_world = "standalone"
        try:
            from engine.studio.world_authoring import ensure_standalone_world

            ensure_standalone_world()
        except Exception:
            pass

    state = StateManager(world_name=target_world)
    if not is_character_dm and not standalone_mode and not state.world_rules:
        raise HTTPException(status_code=404, detail="World not found")
    if standalone_mode:
        state.world_rules = {}

    persona_found = None
    if req.persona_id:
        from engine.studio.library_manager import find_persona_by_id

        persona_found = find_persona_by_id(req.persona_id)
        if not persona_found:
            raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")

    active_chars = []
    for name in req.characters:
        char_data = _resolve_runtime_character_token(state, name)
        if char_data is not None:
            active_chars.append(char_data)

    if is_character_dm:
        target_seed = state.get_character(target_char_id) or state.characters.get(target_char_id)
        if target_seed is None:
            raise HTTPException(
                status_code=500,
                detail=f"Sandbox '{sandbox_world_id}' missing target character '{target_char_id}'",
            )
        _inject_runtime_npc_character(
            state=state,
            active_chars=active_chars,
            npc_id=target_char_id,
            npc_character=target_seed,
        )

    target_seed = None
    if is_character_dm:
        target_char_id = str(req.target_character_id or "").strip().lower()
        if not target_char_id:
            raise HTTPException(status_code=400, detail="target_character_id is required for character_dm")
        source_world = str(req.target_world_id or req.world or "standalone").strip().lower() or "standalone"
        try:
            from engine.studio.library_manager import load_character

            target_seed = load_character(source_world, target_char_id) or load_character("standalone", target_char_id)
        except Exception:
            target_seed = None
        if target_seed is None:
            raise HTTPException(
                status_code=404,
                detail=f"Target character '{target_char_id}' not found (world='{source_world}')",
            )
        _inject_runtime_npc_character(
            state=state,
            active_chars=active_chars,
            npc_id=target_char_id,
            npc_character=target_seed,
        )

    _ensure_runtime_user_character(
        state=state,
        active_chars=active_chars,
        user_character_id=req.user_character,
        persona_character=(persona_found or {}).get("character"),
    )
    # Additional safety: if the normal user injection path missed due token mismatch,
    # retry with robust token resolution.
    if not any(
        str((c or {}).get("character_id") or (c or {}).get("char_key") or (c or {}).get("name") or "").strip().lower()
        == str(req.user_character or "").strip().lower()
        for c in active_chars
    ):
        fallback_user = _resolve_runtime_character_token(state, req.user_character)
        if fallback_user is not None and fallback_user not in active_chars:
            active_chars.append(fallback_user)
    # Fail loudly instead of silently starting an empty scene.
    if not active_chars:
        _available = []
        for k, v in (getattr(state, "characters", {}) or {}).items():
            if not isinstance(v, dict):
                continue
            _available.append(
                {
                    "key": str(k),
                    "character_id": str(v.get("character_id") or ""),
                    "char_key": str(v.get("char_key") or ""),
                    "name": str(v.get("name") or ""),
                }
            )
        raise HTTPException(
            status_code=400,
            detail={
                "message": "No scene characters could be resolved from selected PC/NPC tokens.",
                "requested": {
                    "user_character": req.user_character,
                    "characters": list(req.characters or []),
                    "world": target_world,
                },
                "available_characters": _available[:40],
            },
        )

    systems = dict(req.systems or {})
    # Backward-compatible defaults (functionality first):
    # - inventory follows explicit toggle, else legacy use_inventory, else on
    if is_character_dm:
        # Sandbox DM is lore-only: no mechanics, no world hard rules, no NPC intent.
        # Memory + analyst stay on so the chat can build private canon.
        systems.setdefault("inventory", False)
        systems.setdefault("techniques", False)
        systems.setdefault("npc_intent", False)
        systems.setdefault("rules_validation", False)
        systems.setdefault("analyst", True)
        systems.setdefault("memory", True)
    else:
        systems.setdefault("inventory", bool(req.use_inventory) if req.use_inventory is not None else True)
        systems.setdefault("techniques", True)
        systems.setdefault("npc_intent", True)
        systems.setdefault("rules_validation", True)
        systems.setdefault("analyst", True)
        systems.setdefault("memory", True)

    GAME_SESSION["context"] = create_context(
        state_manager=state,
        characters=active_chars,
        user_character=req.user_character,
        scene=req.scene,
        mode=req.mode,
        token_economy_preset=req.token_economy_preset,
        rp_style="balanced",
        use_inventory=bool(systems.get("inventory", True)),
    )
    GAME_SESSION["context"]["systems"] = systems
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""
    if is_character_dm:
        GAME_SESSION["context"]["chat_mode"] = "character_dm"
        GAME_SESSION["context"]["target_character_id"] = target_char_id
        GAME_SESSION["context"]["target_character_name"] = target_name
        GAME_SESSION["context"]["target_world_id"] = source_world_id
        GAME_SESSION["context"]["sandbox_world_id"] = sandbox_world_id
        GAME_SESSION["context"]["world_state"] = ""
        try:
            roster_names = [str((c or {}).get("name") or (c or {}).get("character_id") or "?") for c in active_chars]
            print(
                f"[character_dm] sandbox={sandbox_world_id!r} target={target_char_id!r} "
                f"source_world={source_world_id!r} active_chars={roster_names}"
            )
        except Exception:
            pass

    if req.persona_id:
        from engine.studio_ops import find_persona_by_id

        found = find_persona_by_id(req.persona_id)
        if not found:
            raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")
        GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
        _inject_persona_bootstrap(GAME_SESSION["context"], found.get("character") or {})
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""

    if req.persona_id:
        try:
            from engine.studio_ops import find_persona_by_id

            found = find_persona_by_id(req.persona_id)
            if not found:
                raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")
            GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
            _inject_persona_bootstrap(GAME_SESSION["context"], found.get("character") or {})
        except HTTPException:
            raise
        except Exception as ex:
            raise HTTPException(status_code=500, detail=f"Persona bootstrap failed: {ex}") from ex
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""
    if is_character_dm:
        GAME_SESSION["context"]["chat_mode"] = "character_dm"
        GAME_SESSION["context"]["target_character_id"] = target_char_id
        GAME_SESSION["context"]["target_world_id"] = str(req.target_world_id or req.world or "standalone").strip().lower()
        # Character DM memory must not bleed into authored-world entity graph.
        GAME_SESSION["context"]["memory_isolated"] = True
        try:
            roster_names = [str((c or {}).get("name") or (c or {}).get("character_id") or "?") for c in active_chars]
            print(
                f"[character_dm] user={req.user_character!r} target={GAME_SESSION['context']['target_character_id']!r} "
                f"active_chars={roster_names}"
            )
        except Exception:
            pass

    persona_display_name = ""
    if req.persona_id:
        found = persona_found
        GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
        _inject_persona_bootstrap(GAME_SESSION["context"], (found or {}).get("character") or {})
        persona_display_name = str((((found or {}).get("character") or {}).get("name") or "")).strip()

    ensure_user_character_label(GAME_SESSION["context"], persona_name=persona_display_name)

    if req.persona_only:
        ctx = GAME_SESSION["context"]
        te = ctx.setdefault("token_economy", {})
        te["rag_top_k"] = 0
        te["rag_max_chars"] = 0
        te["dialogue_bank_top_k"] = 0
        te["dialogue_bank_max_chars"] = 0
        cur_wr = te.get("world_rules_max_chars")
        cur_i = int(cur_wr) if cur_wr is not None else 8000
        te["world_rules_max_chars"] = min(cur_i, 900)
        te["technique_text_max_chars"] = min(int(te.get("technique_text_max_chars") or 400), 200)
        ctx["persona_only_mode"] = True
    GAME_SESSION["turn_log"] = []
    GAME_SESSION["session_id"] = None
    GAME_SESSION["session_label"] = req.session_label or None
    GAME_SESSION["latest_turn_runtime"] = None
    _sync_ui_prefs_into_context()
    try:
        from engine.memory_router import resolve_memory_router_tier, resolve_memory_embeddings_enabled

        GAME_SESSION["context"]["memory_router_tier"] = resolve_memory_router_tier(
            req.mode, os.getenv("MEMORY_ROUTER_TIER")
        )
        GAME_SESSION["context"]["memory_embeddings_enabled"] = resolve_memory_embeddings_enabled(state.config)
    except Exception:
        pass

    bootstrap = _derive_bootstrap_messages(
        state=state,
        standalone_mode=standalone_mode or is_character_dm,
        is_character_dm=is_character_dm,
        target_seed=target_seed,
    )
    bootstrap_panels: List[Dict[str, Any]] = []
    if bootstrap["world_intro"]:
        bootstrap_panels.append({"type": "system", "subtype": "world_intro", "text": bootstrap["world_intro"]})
    if bootstrap["character_first_message"]:
        bootstrap_panels.append(
            {
                "type": "dialogue",
                "speaker": bootstrap["character_first_speaker"] or "Character",
                "text": bootstrap["character_first_message"],
            }
        )
    if bootstrap_panels:
        GAME_SESSION["turn_log"] = [
            {
                "turn": 0,
                "user_input": None,
                "panels": bootstrap_panels,
                "scene": req.scene,
                "timestamp": datetime.now().isoformat(),
                "bootstrap": True,
            }
        ]
        try:
            init_sid = _autosave_game_session_turn_log()
            if init_sid:
                GAME_SESSION["session_id"] = init_sid
        except Exception as ex:
            print(f"[API] init autosave: {ex}")

    init_payload = {
        "status": "success",
        "message": "Engine initialized",
        "characters": active_chars,
        "config": state.config,
        "turn_count": 0,
        "world_state": GAME_SESSION["context"].get("world_state") or "",
        "chrono": GAME_SESSION["context"].get("chrono") or {},
        "session_prefs": GAME_SESSION["context"].get("session_prefs") or _default_session_prefs(),
        "global_inventory": GAME_SESSION["context"].get("global_inventory") or [],
        "systems": GAME_SESSION["context"].get("systems") or {},
        "metadata": {
            # Canonical runtime slug. Character DM points at its private sandbox world.
            "world": str(getattr(state, "world_name", "") or target_world or "").strip().lower() or target_world,
            "standalone": bool(standalone_mode),
            "chat_mode": dm_mode if is_character_dm else None,
            "sandbox_world_id": sandbox_world_id or None,
            "source_world_id": source_world_id or None,
            "target_character_id": target_char_id or None,
            "target_character_name": target_name or None,
            "user_character": str(req.user_character or "").strip().lower(),
            "user_character_label": str(
                GAME_SESSION["context"].get("user_character_label") or ""
            ).strip(),
        },
        "user_character_label": str(
            GAME_SESSION["context"].get("user_character_label") or ""
        ).strip(),
        "bootstrap_turn": (
            {
                "turn": 0,
                "user_input": "",
                "panels": bootstrap_panels,
                "scene": req.scene,
                "turn_count": 0,
                "characters": active_chars,
            }
            if bootstrap_panels
            else None
        ),
    }
    sid = GAME_SESSION.get("session_id")
    if sid:
        init_payload["session_id"] = sid
    init_payload["session_label"] = GAME_SESSION.get("session_label") or ""
    return init_payload


@app.get("/api/worlds")
def list_worlds():
    """World folders that have a config.json (playable or authorable)."""
    return {"worlds": world_authoring.list_world_ids()}


@app.get("/api/home/catalog")
def home_catalog():
    """Worlds, personas, and resume snapshot for the Home / Library UI."""
    try:
        from engine.home_catalog import build_home_catalog

        return build_home_catalog()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/authoring/create-world")
def authoring_create_world(body: AuthoringCreateWorld):
    """
    Create worlds/<slug>/ with config.json, world.json, empty characters/techniques,
    starter examples.json, and universe.json. Pure JSON — no LLM.
    """
    slug = _validate_world_slug(body.world_slug)
    root = os.path.join(str(_PROJECT_ROOT), "worlds", slug)
    cfg = os.path.join(root, "config.json")
    if os.path.exists(cfg) and not body.overwrite:
        raise HTTPException(
            status_code=409,
            detail="That world id already exists. Choose another id or pass overwrite=true (rewrites core files).",
        )
    try:
        world_authoring.create_world_bundle(
            body.world_slug.strip().lower(),
            body.display_name.strip(),
            system_directive=body.system_directive,
            narrator_style=body.narrator_style,
            setting_blob=body.setting_blob,
            world_json_key=body.world_json_key or "setting",
            magic_system_label=body.magic_system_label,
            ultimate_label=body.ultimate_label,
            health_label=body.health_label,
            resource_label=body.resource_label,
            include_second_resource=body.include_second_resource,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "created", "world": body.world_slug.strip().lower()}


@app.post("/api/authoring/character")
def authoring_upsert_character(body: AuthoringCharacterBody):
    """Merge one character into worlds/<world>/characters.json from form-shaped fields."""
    w = _validate_world_slug(body.world)
    data = body.model_dump(exclude={"world"})
    try:
        key, char = world_authoring.build_character_record(data)
        world_authoring.merge_character_into_file(w, key, char)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        from engine.studio.world_authoring import mark_studio_dirty_if_active

        mark_studio_dirty_if_active(GAME_SESSION, body.world.strip().lower())
    except Exception:
        pass
    return {"status": "saved", "world": body.world, "key": key, "name": char["name"]}


@app.post("/api/authoring/techniques")
def authoring_merge_techniques(body: AuthoringTechniquesBody):
    """Parse free text into techniques.json entries."""
    try:
        parsed = world_authoring.parse_techniques_blob(body.text)
        if not parsed:
            raise HTTPException(status_code=400, detail="No techniques parsed. Use 'Name | description' per line or blocks separated by blank lines.")
        n = world_authoring.merge_techniques_into_file(body.world.strip().lower(), parsed, replace=body.replace)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        from engine.studio.world_authoring import mark_studio_dirty_if_active

        mark_studio_dirty_if_active(GAME_SESSION, body.world.strip().lower())
    except Exception:
        pass
    return {"status": "saved", "world": body.world, "count": n}


def _import_resolve_world_id(world_id: Optional[str]) -> str:
    w = (world_id or "standalone").strip().lower() or "standalone"
    if w == "standalone":
        from engine.studio.world_authoring import ensure_standalone_world

        ensure_standalone_world()
        return w
    from engine.studio.world_authoring import world_exists

    if not world_exists(w):
        from engine.card_ingestor import _ensure_world_scaffold

        try:
            _ensure_world_scaffold(w)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex
    return w


@app.post("/api/import/card")
async def import_character_card(
    file: UploadFile = File(...),
    world_id: Optional[str] = Form(None),
    char_id: Optional[str] = Form(None),
    overwrite: Union[bool, str] = Form(False),
):
    """
    Ingest a SillyTavern card (PNG ccv3/chara or JSON) into the Studio library (+ world override when applicable).
    """
    from engine.card_parser import PNG_SIGNATURE, CardParseError
    from engine.studio.studio_character_import import import_sillytavern_card_bytes

    _ = _form_bool(overwrite)  # reserved for legacy clients — studio import allocates unique ids
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload — choose a PNG or JSON card file.")
    fn = (file.filename or "").lower()
    is_png = fn.endswith(".png") or raw.startswith(PNG_SIGNATURE)
    is_json = fn.endswith(".json")
    if not is_png and not is_json:
        if raw.startswith(PNG_SIGNATURE):
            is_png = True
        else:
            try:
                head = raw.decode("utf-8").lstrip()
                if head.startswith("{") or head.startswith("["):
                    is_json = True
            except UnicodeDecodeError:
                pass
    if not is_png and not is_json:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Upload a .png or .json SillyTavern card.",
        )
    if fn.endswith(".png") and not raw.startswith(PNG_SIGNATURE):
        raise HTTPException(
            status_code=400,
            detail="No character data found in PNG. Is this a SillyTavern character card?",
        )
    if is_json:
        import json as _json

        try:
            _json.loads(raw.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON file") from None

    wid = _import_resolve_world_id(world_id)
    cid = (char_id or "").strip().lower() or None
    try:
        out = import_sillytavern_card_bytes(raw, wid, char_id=cid)
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "status": "imported",
        "success": True,
        "world_id": out["world_id"],
        "char_id": out["char_id"],
        "entity_id": out.get("entity_id") or 0,
        "name": out["name"],
        "source": out["source"],
        "review_required": out.get("review_required", False),
        "character": out["character"],
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/text")
def import_character_text(body: ImportTextBody):
    """Legacy route: plaintext → Architect extraction → Studio persistence (same as /api/import/plaintext)."""
    from fastapi.responses import JSONResponse

    from engine.studio.studio_character_import import import_from_plaintext_struct

    text = (body.description or "").strip()
    if not text:
        return JSONResponse({"error": "text cannot be empty"}, status_code=400)
    if len(text) < 20:
        return JSONResponse({"error": "text is too short to extract a character from"}, status_code=400)
    wid = _import_resolve_world_id(body.world_id)
    api_key = GAME_SESSION.get("groq_api_key_override")
    if isinstance(api_key, str):
        api_key = api_key.strip() or None
    else:
        api_key = None
    try:
        out = import_from_plaintext_struct(text, wid, api_key_override=api_key)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {
        "status": "imported",
        "success": True,
        **out,
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/plaintext")
def import_plaintext_character(body: ImportPlaintextBody):
    """Architect extraction from freeform text → Studio character."""
    from fastapi.responses import JSONResponse

    from engine.studio.studio_character_import import import_from_plaintext_struct

    text = (body.text or "").strip()
    if not text:
        return JSONResponse({"error": "text cannot be empty"}, status_code=400)
    if len(text) < 20:
        return JSONResponse({"error": "text is too short to extract a character from"}, status_code=400)
    wid = _import_resolve_world_id(body.world_id)
    api_key = GAME_SESSION.get("groq_api_key_override")
    if isinstance(api_key, str):
        api_key = api_key.strip() or None
    else:
        api_key = None
    try:
        out = import_from_plaintext_struct(text, wid, api_key_override=api_key)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {
        "status": "imported",
        "success": True,
        **out,
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/preview")
async def import_character_preview(file: UploadFile = File(...)):
    """Parse a card file without writing; for UI confirmation before import."""
    from engine.card_ingestor import preview_card
    from engine.card_parser import CardParseError

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload — choose a PNG or JSON card file.")
    try:
        return preview_card(raw)
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _lore_key_display_title(key: str) -> str:
    """world.json keys are snake_case; expose readable Title Case in the encyclopedia."""
    base = str(key).replace("_", " ").strip()
    return base.title() if base else str(key)


_LORE_CATEGORY = {
    "physics": "Lore",
    "soul": "Religion & Soul",
    "vows": "Religion & Vows",
    "advanced_operations": "History & Ops",
    "barriers": "Locations & Barriers",
    "phenomena": "History & Phenomena",
    "locations": "Locations",
}


@app.get("/api/world_lore")
def get_world_lore(world: str = "jjk"):
    """Browsable encyclopedia entries from worlds/<world>/world.json (string fields)."""
    world = _validate_world_slug(world)
    path = os.path.join(str(_PROJECT_ROOT), "worlds", world, "world.json")
    if not os.path.isfile(path):
        return {"entries": [], "world": world}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"entries": [], "world": world, "error": "unreadable"}
    if not isinstance(data, dict):
        return {"entries": [], "world": world}
    entries = []
    for key, val in data.items():
        if not isinstance(val, str):
            continue
        title = _lore_key_display_title(key)
        cat = _LORE_CATEGORY.get(str(key), "Lore")
        body = val.strip()
        preview = body if len(body) <= 400 else body[:397] + "…"
        entries.append(
            {
                "id": str(key),
                "title": title,
                "category": cat,
                "body": body,
                "preview": preview,
            }
        )
    chars_path = os.path.join(
        str(_PROJECT_ROOT), "worlds", world, "characters.json"
    )
    # Load global library for fallback
    lib_path = os.path.join(str(_PROJECT_ROOT), "library", "characters.json")
    library = {}
    if os.path.isfile(lib_path):
        try:
            with open(lib_path, "r", encoding="utf-8") as lf:
                library = json.load(lf)
        except: pass

    if os.path.isfile(chars_path):
        try:
            with open(chars_path, "r", encoding="utf-8") as cf:
                roster = json.load(cf)
        except Exception:
            roster = {}
        if isinstance(roster, dict):
            for key, cdata in roster.items():
                if not isinstance(cdata, dict):
                    continue
                
                # Merge with library if cdata is sparse
                lib_data = library.get(key, {})
                full_data = {**lib_data, **cdata}
                
                display = (full_data.get("name") or str(key) or "?").strip()
                bits = []
                for field in ("bio", "description", "appearance", "personality", "psychology_and_rp", "speech_style", "combat_behavior"):
                    val = full_data.get(field)
                    if isinstance(val, str) and val.strip():
                        label = str(field).replace("_", " ").title()
                        bits.append(f"{label}: {val.strip()}")
                
                body = "\n\n".join(bits) if bits else "No written bio fields on this character."
                preview = body if len(body) <= 400 else body[:397] + "…"
                entries.append(
                    {
                        "id": f"person:{key}",
                        "title": display,
                        "category": "People",
                        "body": body,
                        "preview": preview,
                    }
                )
    entries.sort(key=lambda e: (e["category"], e["title"].lower()))
    return {"entries": entries, "world": world}


@app.get("/api/worlds")
def list_worlds():
    """World folders that have a config.json (playable or authorable)."""
    return {"worlds": world_authoring.list_world_ids()}


@app.get("/api/home/catalog")
def home_catalog():
    """Worlds, personas, and resume snapshot for the Home / Library UI."""
    try:
        from engine.home_catalog import build_home_catalog

        return build_home_catalog()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/authoring/create-world")
def authoring_create_world(body: AuthoringCreateWorld):
    """
    Create worlds/<slug>/ with config.json, world.json, empty characters/techniques,
    starter examples.json, and universe.json. Pure JSON — no LLM.
    """
    root = os.path.join(str(_PROJECT_ROOT), "worlds", body.world_slug)
    cfg = os.path.join(root, "config.json")
    if os.path.exists(cfg) and not body.overwrite:
        raise HTTPException(
            status_code=409,
            detail="That world id already exists. Choose another id or pass overwrite=true (rewrites core files).",
        )
    try:
        world_authoring.create_world_bundle(
            body.world_slug.strip().lower(),
            body.display_name.strip(),
            system_directive=body.system_directive,
            narrator_style=body.narrator_style,
            setting_blob=body.setting_blob,
            world_json_key=body.world_json_key or "setting",
            magic_system_label=body.magic_system_label,
            ultimate_label=body.ultimate_label,
            health_label=body.health_label,
            resource_label=body.resource_label,
            include_second_resource=body.include_second_resource,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "created", "world": body.world_slug.strip().lower()}


@app.post("/api/authoring/character")
def authoring_upsert_character(body: AuthoringCharacterBody):
    """Merge one character into worlds/<world>/characters.json from form-shaped fields."""
    data = body.model_dump(exclude={"world"})
    try:
        key, char = world_authoring.build_character_record(data)
        world_authoring.merge_character_into_file(body.world.strip().lower(), key, char)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        from engine.studio_ops import mark_studio_dirty_if_active

        mark_studio_dirty_if_active(GAME_SESSION, body.world.strip().lower())
    except Exception:
        pass
    return {"status": "saved", "world": body.world, "key": key, "name": char["name"]}


@app.post("/api/authoring/techniques")
def authoring_merge_techniques(body: AuthoringTechniquesBody):
    """Parse free text into techniques.json entries."""
    try:
        parsed = world_authoring.parse_techniques_blob(body.text)
        if not parsed:
            raise HTTPException(status_code=400, detail="No techniques parsed. Use 'Name | description' per line or blocks separated by blank lines.")
        n = world_authoring.merge_techniques_into_file(body.world.strip().lower(), parsed, replace=body.replace)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        from engine.studio_ops import mark_studio_dirty_if_active

        mark_studio_dirty_if_active(GAME_SESSION, body.world.strip().lower())
    except Exception:
        pass
    return {"status": "saved", "world": body.world, "count": n}


def _import_resolve_world_id(world_id: Optional[str]) -> str:
    w = (world_id or "standalone").strip().lower() or "standalone"
    if w != "standalone":
        from engine.card_ingestor import _ensure_world_scaffold
        from engine.studio.world_authoring import world_exists

        if not world_exists(w):
            # Welcome/import flows should be able to target missing worlds and
            # auto-scaffold the minimal files expected by the importer.
            _ensure_world_scaffold(w)
            if not world_exists(w):
                raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    return w


@app.post("/api/import/card")
async def import_character_card(
    file: UploadFile = File(...),
    world_id: Optional[str] = Form(None),
    char_id: Optional[str] = Form(None),
    overwrite: Union[bool, str] = Form(False),
):
    """
    Ingest a SillyTavern card (PNG ccv3/chara or JSON) into the Studio library (+ world override when applicable).
    """
    from engine.card_parser import PNG_SIGNATURE, CardParseError
    from engine.studio.studio_character_import import import_sillytavern_card_bytes

    _ = _form_bool(overwrite)  # reserved for legacy clients — studio import allocates unique ids
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload — choose a PNG or JSON card file.")
    fn = (file.filename or "").lower()
    is_png = fn.endswith(".png") or raw.startswith(PNG_SIGNATURE)
    is_json = fn.endswith(".json")
    if not is_png and not is_json:
        if raw.startswith(PNG_SIGNATURE):
            is_png = True
        else:
            try:
                head = raw.decode("utf-8").lstrip()
                if head.startswith("{") or head.startswith("["):
                    is_json = True
            except UnicodeDecodeError:
                pass
    if not is_png and not is_json:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Upload a .png or .json SillyTavern card.",
        )
    if fn.endswith(".png") and not raw.startswith(PNG_SIGNATURE):
        raise HTTPException(
            status_code=400,
            detail="No character data found in PNG. Is this a SillyTavern character card?",
        )
    if is_json:
        import json as _json

        try:
            _json.loads(raw.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON file") from None

    wid = _import_resolve_world_id(world_id)
    cid = (char_id or "").strip().lower() or None
    try:
        out = import_sillytavern_card_bytes(raw, wid, char_id=cid)
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "status": "imported",
        "success": True,
        "world_id": out["world_id"],
        "char_id": out["char_id"],
        "entity_id": out.get("entity_id") or 0,
        "name": out["name"],
        "source": out["source"],
        "review_required": out.get("review_required", False),
        "character": out["character"],
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/text")
def import_character_text(body: ImportTextBody):
    """Legacy route: plaintext → Architect extraction → Studio persistence (same as /api/import/plaintext)."""
    from fastapi.responses import JSONResponse

    from engine.studio.studio_character_import import import_from_plaintext_struct

    text = (body.description or "").strip()
    if not text:
        return JSONResponse({"error": "text cannot be empty"}, status_code=400)
    if len(text) < 20:
        return JSONResponse({"error": "text is too short to extract a character from"}, status_code=400)
    wid = _import_resolve_world_id(body.world_id)
    api_key = GAME_SESSION.get("groq_api_key_override")
    if isinstance(api_key, str):
        api_key = api_key.strip() or None
    else:
        api_key = None
    try:
        out = import_from_plaintext_struct(text, wid, api_key_override=api_key)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {
        "status": "imported",
        "success": True,
        **out,
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/plaintext")
def import_plaintext_character(body: ImportPlaintextBody):
    """Architect extraction from freeform text → Studio character."""
    from fastapi.responses import JSONResponse

    from engine.studio.studio_character_import import import_from_plaintext_struct

    text = (body.text or "").strip()
    if not text:
        return JSONResponse({"error": "text cannot be empty"}, status_code=400)
    if len(text) < 20:
        return JSONResponse({"error": "text is too short to extract a character from"}, status_code=400)
    wid = _import_resolve_world_id(body.world_id)
    api_key = GAME_SESSION.get("groq_api_key_override")
    if isinstance(api_key, str):
        api_key = api_key.strip() or None
    else:
        api_key = None
    try:
        out = import_from_plaintext_struct(text, wid, api_key_override=api_key)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {
        "status": "imported",
        "success": True,
        **out,
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/preview")
async def import_character_preview(file: UploadFile = File(...)):
    """Parse a card file without writing; for UI confirmation before import."""
    from engine.card_ingestor import preview_card
    from engine.card_parser import CardParseError

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload — choose a PNG or JSON card file.")
    try:
        return preview_card(raw)
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _lore_key_display_title(key: str) -> str:
    """world.json keys are snake_case; expose readable Title Case in the encyclopedia."""
    base = str(key).replace("_", " ").strip()
    return base.title() if base else str(key)


_LORE_CATEGORY = {
    "physics": "Lore",
    "soul": "Religion & Soul",
    "vows": "Religion & Vows",
    "advanced_operations": "History & Ops",
    "barriers": "Locations & Barriers",
    "phenomena": "History & Phenomena",
    "locations": "Locations",
}


@app.get("/api/world_lore")
def get_world_lore(world: str = "jjk"):
    """Browsable encyclopedia entries from worlds/<world>/world.json (string fields)."""
    path = os.path.join(str(_PROJECT_ROOT), "worlds", world.strip().lower(), "world.json")
    if not os.path.isfile(path):
        return {"entries": [], "world": world}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"entries": [], "world": world, "error": "unreadable"}
    if not isinstance(data, dict):
        return {"entries": [], "world": world}
    entries = []
    for key, val in data.items():
        if not isinstance(val, str):
            continue
        title = _lore_key_display_title(key)
        cat = _LORE_CATEGORY.get(str(key), "Lore")
        body = val.strip()
        preview = body if len(body) <= 400 else body[:397] + "…"
        entries.append(
            {
                "id": str(key),
                "title": title,
                "category": cat,
                "body": body,
                "preview": preview,
            }
        )
    chars_path = os.path.join(
        str(_PROJECT_ROOT), "worlds", world.strip().lower(), "characters.json"
    )
    if os.path.isfile(chars_path):
        try:
            with open(chars_path, "r", encoding="utf-8") as cf:
                roster = json.load(cf)
        except Exception:
            roster = {}
        if isinstance(roster, dict):
            for key, cdata in roster.items():
                if not isinstance(cdata, dict):
                    continue
                display = (cdata.get("name") or str(key) or "?").strip()
                bits = []
                for field in ("appearance", "personality", "psychology_and_rp", "speech_style", "combat_behavior"):
                    val = cdata.get(field)
                    if isinstance(val, str) and val.strip():
                        label = str(field).replace("_", " ").title()
                        bits.append(f"{label}: {val.strip()}")
                body = "\n\n".join(bits) if bits else "No written bio fields on this character."
                preview = body if len(body) <= 400 else body[:397] + "…"
                entries.append(
                    {
                        "id": f"person:{key}",
                        "title": display,
                        "category": "People",
                        "body": body,
                        "preview": preview,
                    }
                )
    entries.sort(key=lambda e: (e["category"], e["title"].lower()))
    return {"entries": entries, "world": world}


@app.get("/api/world_config")
def get_world_config(world: str = "jjk"):
    """Returns the world's config.json for frontend UI configuration."""
    world = _validate_world_slug(world)
    config_path = os.path.join(str(_PROJECT_ROOT), "worlds", world, "config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[API] Error loading world config: {e}")
            return {}
    return {}


@app.get("/api/roster")
def get_roster(world: str = "jjk"):
    """Dynamically fetches the available characters from the requested world's JSON."""
    world = _validate_world_slug(world)
    state = StateManager(world_name=world, enable_retriever=False)
    if not state.characters:
        raise HTTPException(status_code=404, detail=f"No characters found for world '{world}'")
    
    roster_names = []
    for cid, char_data in state.characters.items():
        if not isinstance(char_data, dict):
            continue
        nm = str(char_data.get("name") or cid or "").strip()
        if nm:
            roster_names.append(nm)
    return {"roster": roster_names}


@app.get("/api/tracks")
def get_tracks(world: str = "jjk"):
    """Fetches a list of available music tracks for the requested world."""
    world = _validate_world_slug(world)
    tracks_dir = os.path.join(str(_PROJECT_ROOT), "worlds", world, "tracks")
    if not os.path.exists(tracks_dir):
        return {"tracks": []}
    
    valid_extensions = {".mp3", ".wav", ".ogg", ".flac"}
    tracks = []
    for f in os.listdir(tracks_dir):
        if os.path.isfile(os.path.join(tracks_dir, f)):
            if any(f.lower().endswith(ext) for ext in valid_extensions):
                tracks.append(f)
    return {"tracks": tracks}


@app.get("/api/music_metadata")
def get_music_metadata(world: str = "jjk"):
    """Fetches the metadata mapping for music tracks."""
    world = _validate_world_slug(world)
    meta_path = os.path.join(str(_PROJECT_ROOT), "worlds", world, "tracks", "metadata.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[API] Error loading music metadata: {e}")
            return {}
    return {}


@app.get("/api/worlds/{world_id}/tracks/{filename}")
def serve_world_track(world_id: str, filename: str):
    """Stream BGM from `worlds/<world_id>/tracks/` (same host as the API; avoid a separate :8080 server)."""
    import re
    from pathlib import Path

    wid = (world_id or "").strip().lower()
    if not wid or not re.match(r"^[a-z0-9][a-z0-9_-]{0,127}$", wid, re.I):
        raise HTTPException(status_code=400, detail="Invalid world id")
    safe = Path(filename or "").name
    if not re.match(r"^[\w.\-()]+\.(mp3|wav|ogg|flac)$", safe, re.I):
        raise HTTPException(status_code=400, detail="Invalid track file")
    root = _PROJECT_ROOT / "worlds" / wid / "tracks"
    try:
        dest = (root / safe).resolve()
        root_r = root.resolve()
        if not str(dest).startswith(str(root_r)) or not dest.is_file():
            raise HTTPException(status_code=404, detail="Track not found")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Track not found")
    ext = dest.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }.get(ext, "application/octet-stream")
    return FileResponse(str(dest), media_type=media, filename=safe)


@app.get("/api/library/tracks/file/{filename}")
def serve_library_track_file(filename: str):
    """Stream BGM from the global ``library/tracks`` pool (any world / session may use these)."""
    import re
    from pathlib import Path

    from engine.library_ops import TRACKS_DIR

    safe = Path(filename or "").name
    if not re.match(r"^[\w.\-()]+\.(mp3|wav|ogg|flac)$", safe, re.I):
        raise HTTPException(status_code=400, detail="Invalid track file")
    try:
        root = TRACKS_DIR.resolve()
        dest = (TRACKS_DIR / safe).resolve()
        if not str(dest).startswith(str(root)) or not dest.is_file():
            raise HTTPException(status_code=404, detail="Track not found")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Track not found")
    ext = dest.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }.get(ext, "application/octet-stream")
    return FileResponse(str(dest), media_type=media, filename=safe)


@app.get("/api/library/tracks/file/{filename}")
def serve_library_track_file(filename: str):
    """Stream BGM from the global ``library/tracks`` pool (any world / session may use these)."""
    import re
    from pathlib import Path

    from engine.library_ops import TRACKS_DIR

    safe = Path(filename or "").name
    if not re.match(r"^[\w.\-()]+\.(mp3|wav|ogg|flac)$", safe, re.I):
        raise HTTPException(status_code=400, detail="Invalid track file")
    try:
        root = TRACKS_DIR.resolve()
        dest = (TRACKS_DIR / safe).resolve()
        if not str(dest).startswith(str(root)) or not dest.is_file():
            raise HTTPException(status_code=404, detail="Track not found")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Track not found")
    ext = dest.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }.get(ext, "application/octet-stream")
    return FileResponse(str(dest), media_type=media, filename=safe)


@app.get("/api/api_status")
def get_api_status():
    """Returns the current status of the AI API (Groq)."""
    return GLOBAL_STATUS


@app.post("/api/admin/backfill-embeddings")
async def trigger_backfill(request: Request):
    """
    Trigger a one-shot background pass that generates embeddings for all events
    that don't have one yet. Safe to call multiple times. Progress in server logs.
    """
    _require_localhost(request)
    import threading
    from engine.memory_retrieval import backfill_embeddings
    thread = threading.Thread(target=backfill_embeddings, daemon=True)
    thread.start()
    return {"status": "backfill started", "check": "server logs for progress"}


@app.post("/api/admin/backfill-embeddings")
async def trigger_backfill():
    """
    Trigger a one-shot background pass that generates embeddings for all events
    that don't have one yet. Safe to call multiple times. Progress in server logs.
    """
    import threading
    from engine.memory_retrieval import backfill_embeddings
    thread = threading.Thread(target=backfill_embeddings, daemon=True)
    thread.start()
    return {"status": "backfill started", "check": "server logs for progress"}


@app.get("/api/rules/session-active")
def rules_session_active():
    """All active HARD RULE rows for the current live session (world + roster characters)."""
    from engine.memory_store import (
        get_active_rules,
        get_entity_id_by_name,
        get_entity_name,
    )

    ctx = GAME_SESSION.get("context")
    if not ctx:
        return {"world_entity_id": None, "rules": []}

    state = ctx.get("state_manager")
    wn = (getattr(state, "world_name", "") or "").strip().lower()
    standalone = bool(ctx.get("standalone")) or wn == "standalone" or not wn

    world_eid = None
    merged: List[Dict[str, Any]] = []

    if not standalone:
        world_eid = get_entity_id_by_name(wn)
        if world_eid:
            for r in get_active_rules("world", world_eid):
                merged.append(
                    {
                        **r,
                        "scope_label": "world",
                        "entity_name": get_entity_name(world_eid) or wn,
                    }
                )

    for c in ctx.get("characters") or []:
        nm = c.get("name")
        if not nm:
            continue
        cid = get_entity_id_by_name(nm)
        if not cid:
            continue
        for r in get_active_rules("character", cid):
            merged.append(
                {
                    **r,
                    "scope_label": "character",
                    "entity_name": nm,
                }
            )

    return {"world_entity_id": world_eid, "rules": merged}


@app.get("/api/rules/lookup")
def rules_lookup(scope: str, slug: Optional[str] = None, name: Optional[str] = None):
    """Resolve catalog slug / character display name → SQLite entities.id for HARD RULE scopes."""
    from engine.memory_store import get_entity_id_by_name

    s = str(scope or "").strip().lower()
    if s == "world":
        key = (slug or "").strip()
        if not key:
            return JSONResponse({"error": "slug required"}, status_code=400)
        eid = get_entity_id_by_name(key)
        return {"scope": "world", "scope_id": eid}

    if s == "character":
        key = (name or slug or "").strip()
        if not key:
            return JSONResponse({"error": "name or slug required"}, status_code=400)
        eid = get_entity_id_by_name(key)
        return {"scope": "character", "scope_id": eid}

    return JSONResponse({"error": "scope must be 'world' or 'character'"}, status_code=400)


@app.get("/api/rules/{scope}/{scope_id}")
def get_rules_route(scope: str, scope_id: int):
    from engine.memory_store import get_active_rules

    sc = scope.strip().lower()
    if sc not in ("world", "character"):
        raise HTTPException(status_code=400, detail="invalid scope")
    return {"rules": get_active_rules(sc, scope_id)}


@app.post("/api/rules")
def create_rule_route(payload: RuleCreatePayload):
    from engine.memory_store import add_rule

    scope = str(payload.scope or "").strip().lower()
    if scope not in ("world", "character"):
        return JSONResponse({"error": "scope must be 'world' or 'character'"}, status_code=400)
    sid = payload.scope_id
    if sid is None or not isinstance(sid, int):
        return JSONResponse({"error": "scope_id must be an integer"}, status_code=400)
    txt = str(payload.rule_text or "").strip()
    if not txt:
        return JSONResponse({"error": "rule_text cannot be empty"}, status_code=400)
    if len(txt) > 300:
        return JSONResponse({"error": "rule_text must be under 300 characters"}, status_code=400)

    rid = add_rule(scope, sid, txt)
    return {"id": rid, "status": "created"}


@app.put("/api/rules/{rule_id}")
def edit_rule_route(rule_id: int, payload: RuleEditPayload):
    from engine.memory_store import update_rule

    txt = str(payload.rule_text or "").strip()
    if not txt:
        return JSONResponse({"error": "rule_text cannot be empty"}, status_code=400)
    if len(txt) > 300:
        return JSONResponse({"error": "rule_text must be under 300 characters"}, status_code=400)
    update_rule(rule_id, txt)
    return {"status": "updated"}


@app.delete("/api/rules/{rule_id}")
def remove_rule_route(rule_id: int):
    from engine.memory_store import delete_rule

    delete_rule(rule_id)
    return {"status": "deleted"}


class AnalystRevertBody(BaseModel):
    """Revert a single Analyst-committed state change."""
    entity_name: str
    attribute: Optional[str] = None  # for attribute reversions
    # for relation reversions:
    predicate: Optional[str] = None
    object_name: Optional[str] = None


@app.post("/api/memory/analyst/revert")
def analyst_revert(body: AnalystRevertBody):
    """God-mode: undo a single Analyst-committed attribute or relation."""
    from engine.memory_store import get_entity_id_by_name, delete_attribute, delete_relation

    subject_id = get_entity_id_by_name(body.entity_name)
    if not subject_id:
        raise HTTPException(status_code=404, detail=f"Entity not found: {body.entity_name!r}")

    if body.attribute:
        reverted = delete_attribute(subject_id, body.attribute)
        return {"status": "reverted" if reverted else "not_found", "type": "attribute"}

    if body.predicate and body.object_name:
        object_id = get_entity_id_by_name(body.object_name)
        if not object_id:
            raise HTTPException(status_code=404, detail=f"Object entity not found: {body.object_name!r}")
        reverted = delete_relation(subject_id, body.predicate, object_id)
        return {"status": "reverted" if reverted else "not_found", "type": "relation"}

    raise HTTPException(status_code=400, detail="Provide either 'attribute' or 'predicate'+'object_name'")


@app.post("/api/context/patch_character")
def patch_character_state(body: CharacterPatchBody):
    """
    God-mode: mutate authoritative character stats or scene roster.
    Single-player session only (GAME_SESSION).
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")

    ctx = GAME_SESSION["context"]
    sm = ctx.get("state_manager")
    if sm is None:
        raise HTTPException(status_code=400, detail="Invalid session context")

    key = (body.name or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="Character name required")

    if body.present is False:
        ctx["characters"] = [c for c in ctx["characters"] if c.get("name", "").lower() != key.lower()]
    elif body.present is True:
        if not any(c.get("name", "").lower() == key.lower() for c in ctx["characters"]):
            ch = sm.get_character(key)
            if ch:
                ctx["characters"].append(ch)
    else:
        target = get_active_character(ctx, key)
        if not target:
            raise HTTPException(status_code=404, detail=f"Character not in scene: {key}")
        st = target.setdefault("state", {})
        stats = st.setdefault("stats", {})
        if body.hp is not None:
            stats["hp"] = int(body.hp)
        if body.max_hp is not None:
            stats["max_hp"] = int(body.max_hp)
        if body.energy is not None:
            stats["energy"] = int(body.energy)
        if body.max_energy is not None:
            stats["max_energy"] = int(body.max_energy)
        if body.stats_patch:
            for raw_k, raw_v in body.stats_patch.items():
                k = str(raw_k).strip()
                if not k:
                    continue
                try:
                    stats[k] = int(raw_v)
                except (TypeError, ValueError):
                    continue
        from engine.combat_state import sync_incapacitation_from_hp
        from engine.memory_store import push_state_to_db

        sync_incapacitation_from_hp(target)
        try:
            push_state_to_db(
                target,
                session_id=ctx.get("memory_session_id"),
                turn_number=ctx.get("turn_count"),
            )
        except Exception as ex:
            print(f"[API] patch_character push_state_to_db: {ex}")

    try:
        prev_mem = ctx.get("memory_session_id")
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        if prev_mem and sid and str(prev_mem) != str(sid):
            try:
                from engine.memory_store import rebind_session_memory

                rebind_session_memory(str(prev_mem), str(sid))
            except Exception as ex:
                print(f"[memory] rebind: {ex}")
        ctx["memory_session_id"] = sid
    except Exception as ex:
        print(f"[API] patch_character save warning: {ex}")

    return {
        "status": "patched",
        "characters": ctx["characters"],
        "world_state": ctx.get("world_state") or "",
    }


@app.get("/api/session_ui_prefs")
def get_session_ui_prefs():
    inf = GAME_SESSION.get("inference") or {}
    return {
        "inference": inf,
        "has_groq_override": bool(GAME_SESSION.get("groq_api_key_override")),
    }


@app.post("/api/session_ui_prefs")
def post_session_ui_prefs(body: SessionUIPrefsBody):
    if body.inference is not None:
        cur = dict(GAME_SESSION.get("inference") or {})
        patch = body.inference.model_dump(exclude_none=True)
        cur.update(patch)
        GAME_SESSION["inference"] = cur
    if body.groq_api_key is not None:
        s = (body.groq_api_key or "").strip()
        GAME_SESSION["groq_api_key_override"] = s or None
    _sync_ui_prefs_into_context()
    return {
        "status": "ok",
        "inference": GAME_SESSION.get("inference") or {},
        "has_groq_override": bool(GAME_SESSION.get("groq_api_key_override")),
    }


@app.get("/api/session/play_prefs")
def get_session_play_prefs():
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    return {"status": "ok", "prefs": _play_prefs_from_context(ctx)}


@app.post("/api/session/play_prefs")
def post_session_play_prefs(body: SessionPlayPrefsBody):
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    _apply_play_prefs_patch(ctx, body)
    # Prefs live in context; full DB rewrite on every slider tick made chapter pacing feel stuck.
    prefs = _play_prefs_from_context(ctx)
    return {
        "status": "ok",
        "prefs": prefs,
        "scene": prefs["scene"],
        "chrono": ctx.get("chrono") or {},
        "session_prefs": ctx.get("session_prefs") or {},
    }


@app.post("/api/turn")
async def play_turn(req: TurnRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")

    if GAME_SESSION.get("studio_dirty"):
        try:
            from engine.studio.world_authoring import reload_game_session_state_from_disk

            reload_game_session_state_from_disk(GAME_SESSION)
        except Exception as ex:
            print(f"[studio] reload after disk edit failed: {ex}")

    _sync_ui_prefs_into_context()
    pre_turn_context = _context_for_runtime_snapshot(GAME_SESSION["context"])
    
    from engine.pipeline import TurnPipeline
    pipeline = TurnPipeline(req.user_input, GAME_SESSION["context"])
    turn_data = await pipeline.run()
    
    # Update global API status
    if "api_status" in turn_data:
        GLOBAL_STATUS["groq"] = turn_data["api_status"]

    if "error" in turn_data:
        return {"error": turn_data["error"]}
    
    command_mode = bool((turn_data.get("diagnostics") or {}).get("command_mode"))
    turn_entry = {
        "turn": GAME_SESSION["context"].get("turn_count", 0),
        "user_input": req.user_input,
        "scene": turn_data.get("scene", ""),
        "timestamp": datetime.now().isoformat(),
    }
    if command_mode:
        turn_entry.update(
            {
                "panels": copy.deepcopy(turn_data.get("panels", [])),
                "diagnostics": copy.deepcopy(turn_data.get("diagnostics", {})),
            }
        )
        GAME_SESSION["latest_turn_runtime"] = None
    else:
        draft0 = _draft_payload_from_turn_data(turn_data)
        turn_entry["drafts"] = [draft0]
        turn_entry["active_draft_index"] = 0
        _sync_turn_entry_active_fields(turn_entry)
        runtime_snapshot = _build_runtime_snapshot(
            turn_no=int(turn_entry.get("turn") or 0),
            user_input=req.user_input,
            pre_context=pre_turn_context,
            draft_contexts=[_context_for_runtime_snapshot(GAME_SESSION["context"])],
            degraded=False,
        )
        turn_entry["_runtime"] = _clone_runtime_dict(runtime_snapshot)
        GAME_SESSION["latest_turn_runtime"] = runtime_snapshot
    GAME_SESSION.setdefault("turn_log", []).append(turn_entry)
    
    sid = _autosave_game_session_turn_log()
    payload = _public_turn_payload(turn_entry)
    ctx = GAME_SESSION["context"]
    payload["chrono"] = copy.deepcopy(ctx.get("chrono") or {})
    payload["session_prefs"] = copy.deepcopy(ctx.get("session_prefs") or _default_session_prefs())
    payload["scene"] = ctx.get("scene", payload.get("scene", ""))
    payload["turn_count"] = ctx.get("turn_count", payload.get("turn", 0))
    if sid:
        payload["session_id"] = sid
    return payload


@app.post("/api/turn/regenerate")
async def regenerate_turn(req: TurnRegenerateRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to regenerate")
    latest_entry = turn_log[-1]
    runtime = _coerce_latest_runtime(latest_entry)
    latest_turn_no = int(latest_entry.get("turn") or 0)
    if req.turn is not None and int(req.turn) != latest_turn_no:
        raise HTTPException(status_code=400, detail="Only the latest turn can be regenerated")
    if not isinstance(latest_entry.get("drafts"), list):
        raise HTTPException(status_code=400, detail="Latest turn is not regeneratable")
    if not isinstance(runtime, dict) or int(runtime.get("turn") or -1) != latest_turn_no:
        raise HTTPException(status_code=400, detail="Draft runtime context unavailable; send a new turn first")
    seed_context = runtime.get("pre_context")
    if not isinstance(seed_context, dict):
        raise HTTPException(status_code=400, detail="Seed context unavailable for regeneration")

    _sync_ui_prefs_into_context()
    base_ctx = _deepcopy_context(seed_context)
    ui_inference = GAME_SESSION.get("inference")
    if isinstance(ui_inference, dict):
        merged_inf = dict(base_ctx.get("inference") or {})
        merged_inf.update(ui_inference)
        base_ctx["inference"] = merged_inf
    if "groq_api_key_override" in GAME_SESSION:
        base_ctx["groq_api_key_override"] = GAME_SESSION.get("groq_api_key_override")

    if req.user_input is not None:
        user_input = str(req.user_input).strip()
        if not user_input:
            raise HTTPException(status_code=400, detail="Edited user message cannot be empty")
        latest_entry["user_input"] = user_input
        runtime["user_input"] = user_input
        latest_entry["_runtime"] = _clone_runtime_dict(runtime)
        GAME_SESSION["latest_turn_runtime"] = runtime
    else:
        user_input = str(runtime.get("user_input") or latest_entry.get("user_input") or "").strip()
    if not user_input:
        raise HTTPException(status_code=400, detail="Latest turn has no user input to regenerate")

    inf = dict(base_ctx.get("inference") or {})

    def _f(key, default):
        v = inf.get(key)
        try:
            return float(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    base_nar = _f("narration_temperature", 0.35)
    base_dec = _f("decision_temperature", 0.15)
    base_fail = _f("failure_temperature", 0.25)
    base_top_p = inf.get("top_p")
    try:
        top_p_f = float(base_top_p) if base_top_p is not None else None
    except (TypeError, ValueError):
        top_p_f = None

    regen_seed = random.randint(1, 2_147_483_647)
    nar_temp = min(1.08, max(0.72, base_nar + random.uniform(0.08, 0.18)))
    dec_temp = min(0.55, max(0.22, base_dec + random.uniform(0.04, 0.12)))
    fail_temp = min(0.85, max(0.35, base_fail + random.uniform(0.05, 0.14)))
    if top_p_f is not None:
        top_p_adj = min(0.99, max(0.75, top_p_f + random.uniform(0.01, 0.04)))
    else:
        top_p_adj = random.uniform(0.88, 0.97)

    sampling = {
        "regenerate": True,
        "seed": regen_seed,
        "narration_temperature": nar_temp,
        "decision_temperature": dec_temp,
        "failure_temperature": fail_temp,
        "top_p": top_p_adj,
        "frequency_penalty": random.uniform(0.0, 0.12),
        "presence_penalty": random.uniform(0.05, 0.18),
    }

    from engine.pipeline import TurnPipeline
    pipeline = TurnPipeline(user_input, base_ctx, sampling=sampling)
    turn_data = await pipeline.run()
    
    if "error" in turn_data:
        raise HTTPException(status_code=500, detail=turn_data["error"])

    new_draft = _draft_payload_from_turn_data(turn_data)
    latest_entry.setdefault("drafts", []).append(new_draft)
    latest_entry["active_draft_index"] = len(latest_entry["drafts"]) - 1
    latest_entry["timestamp"] = datetime.now().isoformat()
    _sync_turn_entry_active_fields(latest_entry)
    turn_log[-1] = latest_entry
    GAME_SESSION["turn_log"] = turn_log

    draft_contexts = runtime.setdefault("draft_contexts", [])
    draft_contexts.append(_context_for_runtime_snapshot(base_ctx))
    runtime["degraded"] = False
    latest_entry["_runtime"] = _clone_runtime_dict(runtime)
    GAME_SESSION["latest_turn_runtime"] = runtime
    GAME_SESSION["context"] = _deepcopy_context(draft_contexts[latest_entry["active_draft_index"]])

    sid = _autosave_game_session_turn_log()
    payload = _public_turn_payload(latest_entry)
    if sid:
        payload["session_id"] = sid
    return payload


@app.post("/api/turn/patch_latest")
def patch_latest_turn(body: TurnPatchLatestRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    if body.user_input is None and body.panels is None:
        raise HTTPException(status_code=400, detail="Provide user_input and/or panels")
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to patch")

    latest_entry = turn_log[-1]
    if bool((latest_entry.get("diagnostics") or {}).get("command_mode")):
        raise HTTPException(status_code=400, detail="Cannot patch command-mode turns")
    if not isinstance(latest_entry.get("drafts"), list) or not latest_entry.get("drafts"):
        raise HTTPException(status_code=400, detail="Latest turn has no editable draft")

    active_draft, _ = _active_draft_from_entry(latest_entry)
    if not isinstance(active_draft, dict):
        raise HTTPException(status_code=400, detail="Active draft missing")

    if body.panels is not None:
        if not isinstance(body.panels, list) or len(body.panels) == 0:
            raise HTTPException(status_code=400, detail="panels must be a non-empty list")

    if body.user_input is not None:
        latest_entry["user_input"] = str(body.user_input).strip()

    if body.panels is not None:
        blob = _assistant_plain_from_panels(body.panels)
        active_draft["panels"] = copy.deepcopy(body.panels)
        active_draft["narration_text"] = blob or str(active_draft.get("narration_text") or "")

    _sync_turn_entry_active_fields(latest_entry)

    runtime = _coerce_latest_runtime(latest_entry)
    if isinstance(runtime, dict):
        if body.user_input is not None:
            runtime["user_input"] = str(body.user_input).strip()
        latest_entry["_runtime"] = _clone_runtime_dict(runtime)
        GAME_SESSION["latest_turn_runtime"] = runtime

    ctx = GAME_SESSION.get("context")
    if isinstance(ctx, dict):
        hist = ctx.get("history")
        if isinstance(hist, list) and hist:
            ui_line = str(latest_entry.get("user_input") or "").strip()
            if body.panels is not None:
                blob = _assistant_plain_from_panels(body.panels)
                if len(hist) >= 2:
                    if body.user_input is not None:
                        hist[-2] = ui_line
                    hist[-1] = blob
                elif len(hist) == 1:
                    hist[-1] = blob
            elif body.user_input is not None and len(hist) >= 2:
                hist[-2] = ui_line

    turn_log[-1] = latest_entry
    GAME_SESSION["turn_log"] = turn_log

    sid = _autosave_game_session_turn_log()
    payload = _public_turn_payload(latest_entry)
    if sid:
        payload["session_id"] = sid
    return payload


@app.post("/api/turn/patch_latest")
def patch_latest_turn(body: TurnPatchLatestRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    if body.user_input is None and body.panels is None:
        raise HTTPException(status_code=400, detail="Provide user_input and/or panels")
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to patch")

    latest_entry = turn_log[-1]
    if bool((latest_entry.get("diagnostics") or {}).get("command_mode")):
        raise HTTPException(status_code=400, detail="Cannot patch command-mode turns")
    if not isinstance(latest_entry.get("drafts"), list) or not latest_entry.get("drafts"):
        raise HTTPException(status_code=400, detail="Latest turn has no editable draft")

    active_draft, _ = _active_draft_from_entry(latest_entry)
    if not isinstance(active_draft, dict):
        raise HTTPException(status_code=400, detail="Active draft missing")

    if body.panels is not None:
        if not isinstance(body.panels, list) or len(body.panels) == 0:
            raise HTTPException(status_code=400, detail="panels must be a non-empty list")

    if body.user_input is not None:
        latest_entry["user_input"] = str(body.user_input).strip()

    if body.panels is not None:
        blob = _assistant_plain_from_panels(body.panels)
        active_draft["panels"] = copy.deepcopy(body.panels)
        active_draft["narration_text"] = blob or str(active_draft.get("narration_text") or "")

    _sync_turn_entry_active_fields(latest_entry)

    runtime = _coerce_latest_runtime(latest_entry)
    if isinstance(runtime, dict):
        if body.user_input is not None:
            runtime["user_input"] = str(body.user_input).strip()
        latest_entry["_runtime"] = copy.deepcopy(runtime)
        GAME_SESSION["latest_turn_runtime"] = runtime

    ctx = GAME_SESSION.get("context")
    if isinstance(ctx, dict):
        hist = ctx.get("history")
        if isinstance(hist, list) and hist:
            ui_line = str(latest_entry.get("user_input") or "").strip()
            if body.panels is not None:
                blob = _assistant_plain_from_panels(body.panels)
                if len(hist) >= 2:
                    if body.user_input is not None:
                        hist[-2] = ui_line
                    hist[-1] = blob
                elif len(hist) == 1:
                    hist[-1] = blob
            elif body.user_input is not None and len(hist) >= 2:
                hist[-2] = ui_line

    turn_log[-1] = latest_entry
    GAME_SESSION["turn_log"] = turn_log

    sid = _autosave_game_session_turn_log()
    payload = _public_turn_payload(latest_entry)
    if sid:
        payload["session_id"] = sid
    return payload


@app.post("/api/turn/draft/select")
def select_turn_draft(req: TurnDraftSelectRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to select")
    latest_entry = turn_log[-1]
    latest_turn_no = int(latest_entry.get("turn") or 0)
    if req.turn is not None and int(req.turn) != latest_turn_no:
        raise HTTPException(status_code=400, detail="Only the latest turn can change active draft")
    drafts = latest_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        raise HTTPException(status_code=400, detail="Latest turn has no drafts")
    idx = int(req.draft_index)
    if idx < 0 or idx >= len(drafts):
        raise HTTPException(status_code=400, detail="Invalid draft index")

    runtime = _coerce_latest_runtime(latest_entry)
    if not isinstance(runtime, dict):
        raise HTTPException(status_code=400, detail="Draft runtime context unavailable")
    draft_contexts = runtime.get("draft_contexts")
    if not isinstance(draft_contexts, list) or idx >= len(draft_contexts):
        raise HTTPException(status_code=400, detail="Draft runtime context unavailable")

    latest_entry["active_draft_index"] = idx
    _sync_turn_entry_active_fields(latest_entry)
    turn_log[-1] = latest_entry
    GAME_SESSION["turn_log"] = turn_log
    latest_entry["_runtime"] = _clone_runtime_dict(runtime)
    GAME_SESSION["context"] = _deepcopy_context(draft_contexts[idx])

    sid = _autosave_game_session_turn_log()
    payload = _public_turn_payload(latest_entry)
    if sid:
        payload["session_id"] = sid
    return payload


@app.get("/api/agendas")
def get_session_agendas():
    """Fetch all active NPC goals from the deterministic state layer."""
    if "context" not in GAME_SESSION:
        return {"agendas": []}
    
    sid = GAME_SESSION.get("session_id")
    if not sid:
        # Fallback to the memory session id if session hasn't been saved yet
        sid = GAME_SESSION["context"].get("memory_session_id")
        
    if not sid:
        return {"agendas": []}
        
    try:
        from engine.agenda_manager import get_active_agendas
        return {"agendas": get_active_agendas(str(sid))}
    except Exception as e:
        print(f"[API] Error fetching agendas: {e}")
        return {"agendas": [], "error": str(e)}


# ══ SESSION MANAGEMENT ENDPOINTS ══════════════════════

@app.get("/api/sessions")
def get_sessions():
    """List all saved sessions with metadata."""
    return {"sessions": list_sessions()}


@app.get("/api/sessions/search")
def search_session_turns(q: str = "", limit: int = 30):
    """Full-text search over stored turn text (user input + narration)."""
    from engine.session_store import search_turns

    q = (q or "").strip()
    if not q:
        return {"results": []}
    lim = max(1, min(int(limit), 100))
    return {"results": search_turns(q, limit=lim)}


@app.get("/api/sessions/search")
def search_session_turns(q: str = "", limit: int = 30):
    """Full-text search over stored turn text (user input + narration)."""
    from engine.session_store import search_turns

    q = (q or "").strip()
    if not q:
        return {"results": []}
    lim = max(1, min(int(limit), 100))
    return {"results": search_turns(q, limit=lim)}


@app.post("/api/save")
def manual_save(req: SaveRequest):
    """Manual save with optional label update."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    
    if req.label:
        GAME_SESSION["session_label"] = req.label
    
    ctx = GAME_SESSION["context"]
    prev_mem = ctx.get("memory_session_id")
    sid = save_session(
        ctx,
        session_id=GAME_SESSION.get("session_id"),
        label=GAME_SESSION.get("session_label"),
        turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", []))
    )
    if not GAME_SESSION.get("session_id"):
        GAME_SESSION["session_id"] = sid
    if prev_mem and sid and str(prev_mem) != str(sid):
        try:
            from engine.memory_store import rebind_session_memory

            rebind_session_memory(str(prev_mem), str(sid))
        except Exception as ex:
            print(f"[memory] rebind: {ex}")
    ctx["memory_session_id"] = sid

    return {"status": "saved", "session_id": sid}


@app.post("/api/load")
def load_game(req: LoadRequest):
    """Load a saved session and rebuild the engine context."""
    from engine.dm_sandbox import is_dm_sandbox_world

    session_data = load_session(req.session_id)
    if not session_data:
        raise HTTPException(status_code=404, detail="Session not found")

    meta = session_data.get("metadata", {})
    ctx_data = session_data.get("context", {})

    # Character DM saves point at a private sandbox world (dm_*). Resolve from
    # metadata first; fall back to the legacy 'standalone' runtime world.
    sandbox_meta = str(meta.get("sandbox_world_id") or "").strip().lower()
    sandbox_ctx = str((ctx_data or {}).get("sandbox_world_id") or "").strip().lower()
    sandbox_world_id = sandbox_meta or sandbox_ctx
    is_dm = (
        str(meta.get("chat_mode") or ctx_data.get("chat_mode") or "").lower() == "character_dm"
        or is_dm_sandbox_world(sandbox_world_id)
    )

    if is_dm and is_dm_sandbox_world(sandbox_world_id):
        wn = sandbox_world_id
    else:
        # Rebuild state manager from the saved world (metadata.world may be legacy-corrupt)
        wn = coerce_session_world_slug(
            meta.get("world"),
            context=ctx_data if isinstance(ctx_data, dict) else {},
            session_id=str(req.session_id),
        )
        if is_dm_sandbox_world(wn):
            sandbox_world_id = wn
        elif wn == "unknown":
            wn = "jjk"

    state = StateManager(world_name=wn)
    
    # Rebuild context
    context = create_context(
        state_manager=state,
        characters=ctx_data.get("characters", []),
        user_character=ctx_data.get("user_character", ""),
        scene=ctx_data.get("scene", ""),
        mode=ctx_data.get("mode", "api"),
        token_economy_preset=None,
        rp_style=ctx_data.get("rp_style", "balanced"),
        use_inventory=ctx_data.get("use_inventory"),
    )
    if isinstance(ctx_data.get("systems"), dict):
        context["systems"] = dict(ctx_data.get("systems") or {})

    # Restore saved state into context
    context["history"] = ctx_data.get("history", [])
    context["important"] = ctx_data.get("important", [])
    context["world_state"] = ctx_data.get("world_state", "")
    context["turn_count"] = ctx_data.get("turn_count", 0)
    context["seen_techniques"] = ctx_data.get("seen_techniques", [])
    context["characters"] = ctx_data.get("characters", [])
    event_log_restored = ctx_data.get("event_log", [])
    context["event_log"] = event_log_restored
    if ctx_data.get("max_his_size") is not None:
        context["max_his_size"] = int(ctx_data["max_his_size"])
    if ctx_data.get("token_economy") and isinstance(ctx_data["token_economy"], dict):
        context["token_economy"] = ctx_data["token_economy"]
    if isinstance(ctx_data.get("global_inventory"), list):
        context["global_inventory"] = ctx_data["global_inventory"]
    if isinstance(ctx_data.get("chrono"), dict):
        context["chrono"] = ctx_data["chrono"]
    if isinstance(ctx_data.get("global_inventory"), list):
        context["global_inventory"] = ctx_data["global_inventory"]
    if isinstance(ctx_data.get("chrono"), dict):
        context["chrono"] = ctx_data["chrono"]
    if isinstance(ctx_data.get("session_prefs"), dict):
        context["session_prefs"] = ctx_data["session_prefs"]
    if isinstance(ctx_data.get("inference"), dict):
        context["inference"] = ctx_data["inference"]
    if "persona_id" in ctx_data:
        context["persona_id"] = ctx_data.get("persona_id")
    if "standalone" in ctx_data:
        context["standalone"] = bool(ctx_data.get("standalone"))
    if "standalone_world_context" in ctx_data:
        context["standalone_world_context"] = ctx_data.get("standalone_world_context")

    # Character DM lineage — restore so prompt + analyst firewall stay scoped.
    for dm_key in (
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "source_world_id",
        "sandbox_world_id",
    ):
        val = ctx_data.get(dm_key) or meta.get(dm_key)
        if val:
            context[dm_key] = val
    if is_dm and not context.get("sandbox_world_id") and is_dm_sandbox_world(wn):
        context["sandbox_world_id"] = wn
    if "persona_id" in ctx_data:
        context["persona_id"] = ctx_data.get("persona_id")
    if "standalone" in ctx_data:
        context["standalone"] = bool(ctx_data.get("standalone"))
    if "standalone_world_context" in ctx_data:
        context["standalone_world_context"] = ctx_data.get("standalone_world_context")

    # Backward-compat: older saves may have user_character id but no player object in characters.
    persona_seed = None
    persona_id_saved = str(ctx_data.get("persona_id") or "").strip()
    if persona_id_saved:
        try:
            from engine.studio.library_manager import find_persona_by_id

            persona_seed = (find_persona_by_id(persona_id_saved) or {}).get("character")
        except Exception:
            persona_seed = None
    _ensure_runtime_user_character(
        state=state,
        active_chars=context["characters"],
        user_character_id=context.get("user_character") or "",
        persona_character=persona_seed,
    )

    context["memory_session_id"] = ctx_data.get("memory_session_id") or req.session_id
    context["memory_migrated"] = bool(ctx_data.get("memory_migrated"))
    context["style_sample"] = (ctx_data.get("style_sample") or "").strip() or context.get("style_sample", "")
    context["memory_router_tier"] = ctx_data.get("memory_router_tier") or (
        "A" if context.get("mode") == "api" else "B"
    )
    if "memory_embeddings_enabled" in ctx_data:
        context["memory_embeddings_enabled"] = bool(ctx_data["memory_embeddings_enabled"])
    else:
        try:
            from engine.memory_router import resolve_memory_embeddings_enabled

            context["memory_embeddings_enabled"] = resolve_memory_embeddings_enabled(state.config)
        except Exception:
            context["memory_embeddings_enabled"] = bool(context.get("memory_embeddings_enabled"))

    try:
        from engine.memory_store import backfill_episodic_from_event_log, count_episodic_for_session

        if not context.get("memory_migrated"):
            msid = (context.get("memory_session_id") or "").strip()
            if msid and count_episodic_for_session(msid) == 0 and event_log_restored:
                backfill_episodic_from_event_log(msid, event_log_restored)
            context["memory_migrated"] = True
    except Exception as ex:
        print(f"[memory] migration skip: {ex}")

    lbl = ctx_data.get("user_character_label")
    if isinstance(lbl, str) and lbl.strip():
        context["user_character_label"] = lbl.strip()
    else:
        ensure_user_character_label(context)

    GAME_SESSION["context"] = context
    GAME_SESSION["turn_log"] = session_data.get("turn_log", [])
    GAME_SESSION["session_id"] = req.session_id
    GAME_SESSION["session_label"] = meta.get("label", "")
    GAME_SESSION["latest_turn_runtime"] = None
    if GAME_SESSION["turn_log"]:
        latest_loaded = GAME_SESSION["turn_log"][-1]
        if isinstance(latest_loaded, dict):
            _coerce_latest_runtime(latest_loaded)
    _sync_ui_prefs_into_context()

    return {
        "status": "loaded",
        "metadata": meta,
        "user_character_label": str(context.get("user_character_label") or "").strip(),
        "characters": context["characters"],
        "scene": context["scene"],
        "turn_count": context["turn_count"],
        "turn_log": GAME_SESSION["turn_log"],
        "config": state.config,
        "world_state": context.get("world_state") or "",
        "event_log": event_log_restored,
        "chrono": context.get("chrono") or {},
        "session_prefs": context.get("session_prefs") or _default_session_prefs(),
        "global_inventory": context.get("global_inventory") or [],
    }


def _timeline_panels_to_text(panels: Any) -> str:
    if not isinstance(panels, list):
        return ""
    bits = []
    for p in panels:
        if not isinstance(p, dict):
            continue
        txt = str(p.get("text") or "").strip()
        if txt:
            bits.append(txt)
    return "\n".join(bits).strip()


def _merge_snapshot_into_context(live: Dict[str, Any], snap: Optional[Dict[str, Any]], truncated: list) -> Dict[str, Any]:
    merged = copy.deepcopy(snap) if isinstance(snap, dict) else copy.deepcopy(live)
    merged["state_manager"] = live.get("state_manager")
    merged["history"] = rebuild_history_from_turn_log(truncated, panels_to_text=_timeline_panels_to_text)
    for keep in (
        "mode",
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "source_world_id",
        "sandbox_world_id",
        "memory_session_id",
        "memory_migrated",
        "memory_router_tier",
        "memory_embeddings_enabled",
        "session_prefs",
        "rp_style",
        "use_inventory",
        "systems",
        "token_economy",
        "style_sample",
        "user_character",
        "user_character_label",
    ):
        if keep in live and keep not in merged:
            merged[keep] = copy.deepcopy(live.get(keep))
    return merged


def _timeline_apply_to_active(max_turn: int) -> Dict[str, Any]:
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    raw_log = GAME_SESSION.get("turn_log") or []
    ok, err = validate_rewind_target(raw_log, max_turn)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    anchor = find_anchor_entry(raw_log, max_turn)
    if not anchor:
        raise HTTPException(status_code=400, detail=f"Turn {max_turn} not found.")
    snap = post_turn_snapshot_from_entry(anchor)
    truncated = truncate_turn_log(raw_log, max_turn)
    live = GAME_SESSION["context"]
    merged = _merge_snapshot_into_context(live, snap, truncated)
    merged["turn_count"] = int(max_turn)
    merged["event_log"] = truncate_event_log(
        merged.get("event_log") or live.get("event_log") or [],
        max_turn,
    )
    GAME_SESSION["context"] = merged
    GAME_SESSION["turn_log"] = truncated
    GAME_SESSION["latest_turn_runtime"] = None
    if truncated:
        latest_loaded = truncated[-1]
        if isinstance(latest_loaded, dict):
            _coerce_latest_runtime(latest_loaded)
    sid = str(GAME_SESSION.get("session_id") or "").strip()
    if sid:
        loaded = load_session(sid) or {}
        meta = loaded.get("metadata") or {}
        meta["turn_count"] = int(max_turn)
        meta["updated_at"] = datetime.now().isoformat()
        persist_pkg = {
            "metadata": meta,
            "context": {k: v for k, v in merged.items() if k != "state_manager"},
            "turn_log": truncated,
        }
        from engine.session_store import persist_session

        persist_session(persist_pkg)
        replace_session_turn_index(sid, truncated)
    return {
        "turn_count": int(max_turn),
        "turn_log": truncated,
        "event_log": merged.get("event_log") or [],
        "characters": merged.get("characters") or [],
        "chrono": merged.get("chrono") or {},
        "global_inventory": merged.get("global_inventory") or [],
    }


@app.post("/api/session/rewind")
def rewind_session(body: TimelineTurnBody):
    """
    Destructively rewind the active session to the end of turn ``body.turn``.
    Later turns and downstream memory are removed permanently.
    """
    try:
        max_turn = int(body.turn)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid turn number.")
    payload = _timeline_apply_to_active(max_turn)
    return {"status": "rewound", **payload}


@app.post("/api/session/branch")
def branch_session(body: TimelineTurnBody):
    """
    Fork a new session from the active timeline at ``body.turn``, then load it.
    Parent session on disk is unchanged.
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        max_turn = int(body.turn)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid turn number.")
    raw_log = GAME_SESSION.get("turn_log") or []
    ok, err = validate_rewind_target(raw_log, max_turn)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    anchor = find_anchor_entry(raw_log, max_turn)
    if not anchor:
        raise HTTPException(status_code=400, detail=f"Turn {max_turn} not found.")
    snap = post_turn_snapshot_from_entry(anchor)
    if not snap:
        raise HTTPException(status_code=400, detail="No checkpoint for that turn.")
    truncated = truncate_turn_log(raw_log, max_turn)
    live = GAME_SESSION["context"]
    parent_sid = str(GAME_SESSION.get("session_id") or "").strip()
    parent_meta = {}
    if parent_sid:
        loaded = load_session(parent_sid)
        if loaded:
            parent_meta = loaded.get("metadata") or {}
    world = coerce_session_world_slug(
        parent_meta.get("world"),
        context=live,
        session_id=parent_sid,
    )
    sm = live.get("state_manager")
    scene = str(live.get("scene") or parent_meta.get("scene") or "untitled")
    label = (body.label or "").strip() or branch_label(
        str(GAME_SESSION.get("session_label") or parent_meta.get("label") or ""),
        max_turn,
        world,
    )

    # Character DM: branch gets its own copy of the parent sandbox so the two
    # timelines diverge without sharing future lore writes.
    parent_sandbox_id = str(
        live.get("sandbox_world_id")
        or parent_meta.get("sandbox_world_id")
        or ""
    ).strip().lower()
    branch_sandbox_id = ""
    is_dm_branch = (
        str(live.get("chat_mode") or parent_meta.get("chat_mode") or "").lower()
        == "character_dm"
    ) and parent_sandbox_id
    if is_dm_branch:
        try:
            from engine.dm_sandbox import copy_dm_sandbox

            branch_sandbox_id = copy_dm_sandbox(parent_sandbox_id)
            world = branch_sandbox_id
        except Exception as ex:
            print(f"[timeline] branch sandbox copy failed: {ex}")
            branch_sandbox_id = ""

    new_sid = _generate_session_id(world, scene, label)
    merged = _merge_snapshot_into_context(live, snap, truncated)
    merged["turn_count"] = int(max_turn)
    merged["memory_session_id"] = new_sid
    if branch_sandbox_id:
        merged["sandbox_world_id"] = branch_sandbox_id
    meta = {
        "session_id": new_sid,
        "world": world,
        "scene": merged.get("scene") or scene,
        "user_character": merged.get("user_character") or parent_meta.get("user_character") or "",
        "user_character_label": str(
            merged.get("user_character_label") or parent_meta.get("user_character_label") or ""
        ).strip(),
        "turn_count": max_turn,
        "label": label[:200],
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "mode": merged.get("mode") or parent_meta.get("mode") or "api",
        "parent_session_id": parent_sid or None,
        "branch_point_turn": max_turn,
        "is_branch": True,
    }
    for key in (
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "source_world_id",
    ):
        val = merged.get(key) or parent_meta.get(key)
        if val:
            meta[key] = val
    if branch_sandbox_id:
        meta["sandbox_world_id"] = branch_sandbox_id
    persist_pkg = {"metadata": meta, "context": {k: v for k, v in merged.items() if k != "state_manager"}, "turn_log": truncated}
    from engine.session_store import persist_session

    persist_session(persist_pkg)
    replace_session_turn_index(new_sid, truncated)
    parent_mem = str(live.get("memory_session_id") or parent_sid or "").strip()
    if parent_mem:
        try:
            from engine.memory_store import clone_session_memory_upto

            clone_session_memory_upto(parent_mem, new_sid, max_turn)
        except Exception as ex:
            print(f"[timeline] branch memory: {ex}")
    load_req = LoadRequest(session_id=new_sid)
    loaded_payload = load_game(load_req)
    return {
        "status": "branched",
        "session_id": new_sid,
        "parent_session_id": parent_sid or None,
        "branch_point_turn": max_turn,
        "label": label,
        **loaded_payload,
    }


@app.patch("/api/sessions/{session_id}")
def patch_saved_session(session_id: str, body: SessionPatchBody):
    """Rename / update metadata for a saved session."""
    if patch_session_metadata(session_id, label=body.label):
        return {"status": "updated"}
    raise HTTPException(status_code=404, detail="Session not found")


@app.patch("/api/sessions/{session_id}")
def patch_saved_session(session_id: str, body: SessionPatchBody):
    """Rename / update metadata for a saved session."""
    if patch_session_metadata(session_id, label=body.label):
        return {"status": "updated"}
    raise HTTPException(status_code=404, detail="Session not found")


@app.delete("/api/sessions/{session_id}")
def remove_session(session_id: str):
    """Delete a saved session."""
    if delete_session(session_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Session not found")


# ══ EXPORT / IMPORT ENDPOINTS ══════════════════════

@app.get("/api/export/{session_id}")
def export_game(session_id: str):
    """Export a session as a downloadable JSON payload."""
    data = export_session(session_id)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found")
    return data


class ImportRequest(BaseModel):
    session_data: dict

@app.post("/api/import")
def import_game(req: ImportRequest):
    """Import a previously exported session."""
    try:
        sid = import_session(req.session_data)
        return {"status": "imported", "session_id": sid}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Import failed: {str(e)}")


# ══ PROGRESSION SYNC ENDPOINTS ══════════════════════

@app.post("/api/sync_progression")
def sync_progression():
    """Push current session character state into the universe layer."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    
    ctx = GAME_SESSION["context"]
    world_name = "unknown"
    if hasattr(ctx.get("state_manager"), "world_name"):
        world_name = ctx["state_manager"].world_name
    
    synced = sync_character_progression(
        world_name,
        ctx.get("characters", []),
        session_id=GAME_SESSION.get("session_id")
    )
    return {"status": "synced", "changes": synced}


@app.get("/api/universe")
def get_universe(world: str = "jjk"):
    """Get the current universe state for a world."""
    return get_universe_state(world)


@app.post("/api/universe/event")
def add_universe_event(description: str, world: str = "jjk"):
    """Record a global event in the universe timeline."""
    record_global_event(world, description, session_id=GAME_SESSION.get("session_id"))
    return {"status": "recorded"}


@app.get("/api/world_web")
def get_world_web():
    """
    Lightweight world-web graph from current context + universe metadata.
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ctx = GAME_SESSION["context"]
    sm = ctx.get("state_manager")
    world = getattr(sm, "world_name", "jjk")
    uni = get_universe_state(world)

    chars = ctx.get("characters", []) or []
    nodes = []
    edges = []
    seen = set()

    scene_name = ctx.get("scene") or "Current scene"
    nodes.append({"id": "scene:current", "label": scene_name, "kind": "scene"})
    seen.add("scene:current")

    for c in chars:
        nm = c.get("name") or "Unknown"
        cid = f"char:{nm.lower().replace(' ', '_')}"
        if cid not in seen:
            nodes.append({"id": cid, "label": nm, "kind": "character"})
            seen.add(cid)
        edges.append({"id": f"e:{cid}:scene", "source": cid, "target": "scene:current", "label": "present"})
        rels = (c.get("state", {}).get("relationships") or {})
        if not isinstance(rels, dict):
            rels = {}
        for target, status in rels.items():
            tid = f"char:{str(target).lower().replace(' ', '_')}"
            if tid not in seen:
                nodes.append({"id": tid, "label": str(target), "kind": "character"})
                seen.add(tid)
            edges.append({
                "id": f"e:{cid}:{tid}:{status}",
                "source": cid,
                "target": tid,
                "label": str(status)[:48] or "relationship",
            })

    for i, ev in enumerate((uni.get("global_events") or [])[-20:]):
        eid = f"event:{i}"
        if isinstance(ev, dict):
            label = str(ev.get("description") or "event")
        else:
            label = str(ev or "event")
        nodes.append({"id": eid, "label": label[:80], "kind": "event"})
        edges.append({"id": f"e:scene:{eid}", "source": "scene:current", "target": eid, "label": "timeline"})

    return {
        "world": world,
        "nodes": nodes,
        "edges": edges,
    }


def _studio_groq_override() -> Optional[str]:
    v = GAME_SESSION.get("groq_api_key_override")
    return str(v).strip() if isinstance(v, str) and str(v).strip() else None


def _persist_studio_relationship_semantics(character: Dict[str, Any]) -> None:
    ctx = GAME_SESSION.get("context") or {}
    sid = str(ctx.get("memory_session_id") or GAME_SESSION.get("session_id") or "").strip()
    if not sid:
        return
    name = (character.get("name") or "").strip()
    if not name:
        return
    triples = character.get("relationship_triples")
    if not isinstance(triples, list):
        return
    try:
        from engine.memory_store import insert_semantic
    except ImportError:
        from memory_store import insert_semantic  # type: ignore

    tn = int(ctx.get("turn_count", 0) or 0)
    for t in triples:
        if not isinstance(t, dict):
            continue
        pred = str(t.get("predicate") or "").strip()
        obj = str(t.get("object") or "").strip()
        if pred and obj:
            try:
                insert_semantic(sid, name, pred, obj, tn, keywords="source:studio")
            except Exception as ex:
                print(f"[studio] semantic triple: {ex}")


@app.get("/api/studio/characters")
def studio_list_characters():
    from engine.studio_ops import ensure_standalone_world, list_studio_characters

    ensure_standalone_world()
    return list_studio_characters()


@app.get("/api/studio/personas")
def studio_list_personas():
    from engine.studio_ops import ensure_standalone_world, list_personas

    ensure_standalone_world()
    return list_personas()


@app.get("/api/studio/character")
def studio_get_character(world_id: str, char_id: str):
    from engine.studio_ops import load_character, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{world_id}' not found")
    c = load_character(w, char_id)
    if not c:
        raise HTTPException(status_code=404, detail="Character not found")
    return {"world_id": w, "char_id": char_id, "character": c}


@app.post("/api/studio/character/save")
def studio_save_character(body: StudioCharacterSaveBody):
    from engine.studio_ops import mark_studio_dirty_if_active, save_studio_character, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{body.world_id}' not found")
    key = (body.char_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="char_key required")
    try:
        save_studio_character(w, key, dict(body.character))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World folder missing")
    mark_studio_dirty_if_active(GAME_SESSION, w)
    if body.persist_semantic:
        _persist_studio_relationship_semantics(dict(body.character))
    return {"status": "saved", "world_id": w, "char_key": key}


@app.post("/api/studio/analyst/character")
def studio_analyst_character(body: StudioAnalystCharacterBody):
    from engine.studio_analyst import run_character_analyst

    api_key = _studio_groq_override()
    return run_character_analyst(
        body.seed or "",
        (body.world_id or "").strip().lower() or None,
        list(body.schema_fields or []),
        api_key_override=api_key,
    )


@app.post("/api/studio/analyst/world")
def studio_analyst_world(body: StudioAnalystWorldBody):
    from engine.studio_analyst import run_world_analyst

    w = (body.world_id or "").strip().lower()
    if not w:
        raise HTTPException(status_code=400, detail="world_id required")
    from engine.studio_ops import world_exists

    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    api_key = _studio_groq_override()
    return run_world_analyst(body.seed or "", w, api_key_override=api_key)


@app.post("/api/studio/portrait")
async def studio_post_portrait(
    file: UploadFile = File(...),
    world_id: str = Form(...),
    char_id: str = Form(...),
):
    from engine.studio_ops import mark_studio_dirty_if_active, portrait_dir, world_exists

    w = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not w or not cid:
        raise HTTPException(status_code=400, detail="world_id and char_id required")
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    fn = (file.filename or "portrait.png").rsplit("/")[-1]
    ext = ".png"
    if "." in fn:
        ext = "." + fn.rsplit(".", 1)[-1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file")
    pd = portrait_dir(w)
    for old in pd.glob(f"{cid}.*"):
        try:
            old.unlink()
        except OSError:
            pass
    dest = pd / f"{cid}{ext}"
    with open(dest, "wb") as out:
        out.write(raw)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"portrait_url": f"/api/studio/portrait?world_id={w}&char_id={cid}"}


@app.get("/api/studio/portrait")
def studio_get_portrait(world_id: str, char_id: str):
    from engine.studio_ops import find_portrait_path, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail="World not found")
    p = find_portrait_path(w, char_id)
    if not p or not p.is_file():
        raise HTTPException(status_code=404, detail="Portrait not found")
    ext = p.suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, "application/octet-stream")
    return FileResponse(
        str(p),
        media_type=media,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.post("/api/studio/world/config")
def studio_world_config(body: StudioWorldConfigBody):
    from engine.studio_ops import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    cfg["mechanics"] = bool(body.mechanics)
    cfg["lore"] = bool(body.lore)
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "config": cfg}


@app.post("/api/studio/world/schema")
def studio_world_schema(body: StudioWorldSchemaBody):
    from engine.studio_ops import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    cfg["character_schema"] = list(body.character_schema or [])
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "character_schema": cfg["character_schema"]}


@app.post("/api/studio/world/techniques")
def studio_world_techniques(body: StudioWorldTechniquesBody):
    from engine.studio_ops import mark_studio_dirty_if_active, world_exists, write_techniques_file

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    tech = body.techniques if isinstance(body.techniques, dict) else {}
    write_techniques_file(w, tech)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "count": len(tech)}


@app.post("/api/studio/world/save")
def studio_world_save(body: StudioWorldSaveBody):
    from engine.studio_ops import load_config, mark_studio_dirty_if_active, merge_world_lore_chunks, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    if body.lore_chunks:
        merge_world_lore_chunks(w, list(body.lore_chunks))
    if body.name and str(body.name).strip():
        cfg = load_config(w)
        cfg["world_name"] = str(body.name).strip()
        save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved"}


@app.post("/api/studio/world/track/upload")
async def studio_world_track_upload(
    file: UploadFile = File(...),
    world_id: str = Form(...),
):
    from engine.studio_ops import mark_studio_dirty_if_active, sanitize_track_filename, world_exists, write_world_track_file

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    raw_name = file.filename or "track.mp3"
    safe, err = sanitize_track_filename(raw_name)
    if err or not safe:
        raise HTTPException(status_code=400, detail=err or "invalid filename")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(raw) > 80 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 80MB)")
    try:
        write_world_track_file(w, safe, raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "filename": safe}


@app.delete("/api/studio/world/track")
def studio_world_track_delete(world_id: str, filename: str):
    from engine.studio_ops import delete_world_track_file, mark_studio_dirty_if_active, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    if not delete_world_track_file(w, filename):
        raise HTTPException(status_code=404, detail="Track not found")
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "deleted"}


@app.post("/api/studio/world/track/metadata")
def studio_world_track_metadata(body: StudioWorldTrackMetaBody):
    from engine.studio_ops import mark_studio_dirty_if_active, set_track_mood_tags, world_exists

    w = (body.world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        set_track_mood_tags(w, body.filename, list(body.mood_tags or []))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Track not found") from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok"}


@app.get("/api/studio/world/{world_id}")
def studio_get_world(world_id: str):
    from engine.studio_ops import studio_world_payload, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        return studio_world_payload(w)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found")


@app.get("/api/world_web")
def get_world_web():
    """
    Lightweight world-web graph from current context + universe metadata.
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ctx = GAME_SESSION["context"]
    sm = ctx.get("state_manager")
    world = getattr(sm, "world_name", "jjk")
    uni = get_universe_state(world)

    chars = ctx.get("characters", []) or []
    nodes = []
    edges = []
    seen = set()

    scene_name = ctx.get("scene") or "Current scene"
    nodes.append({"id": "scene:current", "label": scene_name, "kind": "scene"})
    seen.add("scene:current")

    for c in chars:
        nm = c.get("name") or "Unknown"
        cid = f"char:{nm.lower().replace(' ', '_')}"
        if cid not in seen:
            nodes.append({"id": cid, "label": nm, "kind": "character"})
            seen.add(cid)
        edges.append({"id": f"e:{cid}:scene", "source": cid, "target": "scene:current", "label": "present"})
        rels = (c.get("state", {}).get("relationships") or {})
        if not isinstance(rels, dict):
            rels = {}
        for target, status in rels.items():
            tid = f"char:{str(target).lower().replace(' ', '_')}"
            if tid not in seen:
                nodes.append({"id": tid, "label": str(target), "kind": "character"})
                seen.add(tid)
            edges.append({
                "id": f"e:{cid}:{tid}:{status}",
                "source": cid,
                "target": tid,
                "label": str(status)[:48] or "relationship",
            })

    for i, ev in enumerate((uni.get("global_events") or [])[-20:]):
        eid = f"event:{i}"
        if isinstance(ev, dict):
            label = str(ev.get("description") or "event")
        else:
            label = str(ev or "event")
        nodes.append({"id": eid, "label": label[:80], "kind": "event"})
        edges.append({"id": f"e:scene:{eid}", "source": "scene:current", "target": eid, "label": "timeline"})

    return {
        "world": world,
        "nodes": nodes,
        "edges": edges,
    }


def _studio_groq_override() -> Optional[str]:
    v = GAME_SESSION.get("groq_api_key_override")
    return str(v).strip() if isinstance(v, str) and str(v).strip() else None


def _persist_studio_relationship_semantics(character: Dict[str, Any]) -> None:
    ctx = GAME_SESSION.get("context") or {}
    sid = str(ctx.get("memory_session_id") or GAME_SESSION.get("session_id") or "").strip()
    if not sid:
        return
    name = (character.get("name") or "").strip()
    if not name:
        return
    triples = character.get("relationship_triples")
    if not isinstance(triples, list):
        return
    from engine.memory_store import insert_semantic

    tn = int(ctx.get("turn_count", 0) or 0)
    for t in triples:
        if not isinstance(t, dict):
            continue
        pred = str(t.get("predicate") or "").strip()
        obj = str(t.get("object") or "").strip()
        if pred and obj:
            try:
                insert_semantic(sid, name, pred, obj, tn, keywords="source:studio")
            except Exception as ex:
                print(f"[studio] semantic triple: {ex}")


@app.get("/api/studio/characters")
def studio_list_characters():
    from engine.studio.library_manager import list_studio_characters
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    return list_studio_characters()


@app.get("/api/studio/personas")
def studio_list_personas():
    from engine.studio.library_manager import list_personas
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    return list_personas()


@app.get("/api/studio/character")
def studio_get_character(world_id: str, char_id: str):
    from engine.studio.library_manager import load_character
    from engine.studio.world_authoring import world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{world_id}' not found")
    c = load_character(w, char_id)
    if not c:
        raise HTTPException(status_code=404, detail="Character not found")
    return {"world_id": w, "char_id": char_id, "character": c}


@app.post("/api/studio/character/save")
def studio_save_character(body: StudioCharacterSaveBody):
    from engine.studio.library_manager import save_studio_character
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = body.world_id.strip().lower()
    if w and w != "standalone" and not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{body.world_id}' not found")
    key = (body.char_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="char_key required")
    try:
        save_studio_character(w, key, dict(body.character), is_override=body.is_override)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World folder missing")
    if w and w != "standalone":
        mark_studio_dirty_if_active(GAME_SESSION, w)
    if body.persist_semantic:
        _persist_studio_relationship_semantics(dict(body.character))
    return {"status": "saved", "world_id": w, "char_key": key}

@app.post("/api/studio/character/delete")
def studio_delete_character_endpoint(body: StudioCharacterDeleteBody):
    from engine.studio.library_manager import delete_studio_character

    try:
        out = delete_studio_character(body.world_id.strip().lower(), (body.char_key or "").strip())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found") from None
    if out.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Character not found in this scope")
    return out


@app.post("/api/studio/world/delete")
def studio_delete_world_endpoint(body: StudioWorldDeleteBody):
    from engine.studio.world_authoring import delete_world_folder, mark_studio_dirty_if_active

    wid = (body.world_id or "").strip().lower()
    try:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
        delete_world_folder(wid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found") from None
    return {"status": "deleted", "world_id": wid}


@app.post("/api/studio/character/unlink")
def studio_unlink_character(body: StudioCharacterUnlinkBody):
    from engine.studio.library_manager import unlink_character
    from engine.studio.world_authoring import world_exists, mark_studio_dirty_if_active

    w = body.world_id.strip().lower()
    if w == "standalone" or not world_exists(w):
        raise HTTPException(status_code=404, detail="World not found")
    key = (body.char_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="char_key required")
    
    success = unlink_character(w, key)
    if success:
        mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "unlinked" if success else "not_found", "world_id": w, "char_key": key}


@app.post("/api/studio/character/standalone_clone")
def studio_character_standalone_clone(body: StudioCharacterStandaloneCloneBody):
    from engine.studio.library_manager import ensure_standalone_chat_clone
    from engine.studio.world_authoring import world_exists, ensure_standalone_world

    src_world = (body.world_id or "").strip().lower()
    src_key = (body.char_key or "").strip()
    if not src_world:
        raise HTTPException(status_code=400, detail="world_id required")
    if not src_key:
        raise HTTPException(status_code=400, detail="char_key required")
    if src_world != "standalone" and not world_exists(src_world):
        raise HTTPException(status_code=404, detail=f"World '{src_world}' not found")
    ensure_standalone_world()
    try:
        out = ensure_standalone_chat_clone(src_world, src_key)
    except FileNotFoundError as ex:
        raise HTTPException(status_code=404, detail=str(ex)) from ex
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    return {"status": "ok", **out}


@app.post("/api/studio/analyst/character")
def studio_analyst_character(body: StudioAnalystCharacterBody):
    from engine.studio_analyst import run_character_analyst

    api_key = _studio_groq_override()
    return run_character_analyst(
        body.seed or "",
        (body.world_id or "").strip().lower() or None,
        list(body.schema_fields or []),
        api_key_override=api_key,
    )


@app.post("/api/studio/analyst/world")
def studio_analyst_world(body: StudioAnalystWorldBody):
    from engine.studio_analyst import run_world_analyst

    w = (body.world_id or "").strip().lower()
    if not w:
        raise HTTPException(status_code=400, detail="world_id required")
    from engine.studio.world_authoring import world_exists

    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    api_key = _studio_groq_override()
    return run_world_analyst(body.seed or "", w, api_key_override=api_key)


@app.post("/api/studio/portrait")
async def studio_post_portrait(
    file: UploadFile = File(...),
    char_id: str = Form(...),
    world_id: str = Form(None),
):
    from engine.studio.media_manager import library_portraits_dir, detect_image_ext, remove_existing_portrait_variants
    from engine.studio.world_authoring import mark_studio_dirty_if_active
    from engine.authoring import WORLDS_DIR
    
    cid = _validate_char_id(char_id)
    wid = (world_id or "").strip().lower()
    if wid and wid != "standalone":
        wid = _validate_world_slug(wid)

    data = await file.read()
    if len(data) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 10 MB)")

    fn = file.filename or ""
    try:
        ext = detect_image_ext(data, fn)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail="Unsupported image format") from ex

    if wid and wid != "standalone":
        from engine.studio.world_authoring import world_exists
        if not world_exists(wid):
            raise HTTPException(status_code=404, detail="World not found")
        p_dir = WORLDS_DIR / wid / "portraits"
        p_dir.mkdir(parents=True, exist_ok=True)
        remove_existing_portrait_variants(wid, cid)
        dest = (p_dir / f"{cid}{ext}").resolve()
        if not str(dest).startswith(str(p_dir.resolve())):
            raise HTTPException(status_code=400, detail="Invalid character id")
        with open(dest, "wb") as f:
            f.write(data)
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    else:
        p_dir = library_portraits_dir()
        remove_existing_portrait_variants("standalone", cid)
        dest = (p_dir / f"{cid}{ext}").resolve()
        if not str(dest).startswith(str(p_dir.resolve())):
            raise HTTPException(status_code=400, detail="Invalid character id")
        with open(dest, "wb") as f:
            f.write(data)

    ts = int(time.time_ns())
    base_url = f"/api/studio/portrait?char_id={cid}"
    if wid and wid != "standalone":
        base_url += f"&world_id={wid}"
    return {"status": "uploaded", "portrait_url": f"{base_url}&t={ts}"}


@app.get("/api/studio/portrait")
def studio_get_portrait(char_id: str, world_id: str = None):
    from engine.studio.media_manager import find_portrait_path

    w = (world_id or "").strip().lower()
    p = find_portrait_path(w, char_id)
    if not p:
        raise HTTPException(status_code=404, detail="Portrait not found")
        
    ext = p.suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, "application/octet-stream")
    return FileResponse(
        str(p),
        media_type=media,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.post("/api/studio/world/cover")
async def studio_post_world_cover(
    file: UploadFile = File(...),
    world_id: str = Form(...),
):
    from engine.studio.media_manager import world_cover_dir
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = _validate_world_slug(world_id)
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    fn = (file.filename or "cover.png").rsplit("/")[-1]
    ext = ".png"
    if "." in fn:
        ext = "." + fn.rsplit(".", 1)[-1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(raw) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 10 MB)")
    wd = world_cover_dir(w)
    # Clear old covers
    for old in wd.iterdir():
        if old.is_file():
            try:
                old.unlink()
            except OSError:
                pass
    dest = wd / f"cover{ext}"
    with open(dest, "wb") as out:
        out.write(raw)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"cover_url": f"/api/studio/world/cover?world_id={w}"}


@app.get("/api/studio/world/cover")
def studio_get_world_cover(world_id: str):
    from engine.studio.media_manager import find_world_cover_path
    from engine.studio.world_authoring import world_exists

    w = _validate_world_slug(world_id)
    if not world_exists(w):
        raise HTTPException(status_code=404, detail="World not found")
    p = find_world_cover_path(w)
    if not p or not p.is_file():
        raise HTTPException(status_code=404, detail="Cover not found")
    ext = p.suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(ext, "image/png")
    return FileResponse(p, media_type=media)


@app.post("/api/studio/world/config")
def studio_world_config(body: StudioWorldConfigBody):
    from engine.studio.world_authoring import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    cfg["mechanics"] = bool(body.mechanics)
    cfg["lore"] = bool(body.lore)
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "config": cfg}


@app.post("/api/studio/world/schema")
def studio_world_schema(body: StudioWorldSchemaBody):
    from engine.studio.world_authoring import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    cfg["character_schema"] = list(body.character_schema or [])
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "character_schema": cfg["character_schema"]}


@app.post("/api/studio/world/techniques")
def studio_world_techniques(body: StudioWorldTechniquesBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists, write_techniques_file

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    tech = body.techniques if isinstance(body.techniques, dict) else {}
    write_techniques_file(w, tech)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "count": len(tech)}


@app.post("/api/studio/world/save")
def studio_world_save(body: StudioWorldSaveBody):
    from engine.studio.world_authoring import load_config, mark_studio_dirty_if_active, merge_world_lore_chunks, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    if body.lore_chunks or body.intro_message is not None:
        merge_world_lore_chunks(w, list(body.lore_chunks), intro_message=body.intro_message)
    if body.name and str(body.name).strip():
        cfg = load_config(w)
        cfg["world_name"] = str(body.name).strip()
        save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved"}


@app.post("/api/studio/world/track/upload")
async def studio_world_track_upload(
    file: UploadFile = File(...),
    world_id: str = Form(...),
):
    from engine.studio.media_manager import sanitize_track_filename, write_world_track_file
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    raw_name = file.filename or "track.mp3"
    safe, err = sanitize_track_filename(raw_name)
    if err or not safe:
        raise HTTPException(status_code=400, detail=err or "invalid filename")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(raw) > 80 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 80MB)")
    try:
        write_world_track_file(w, safe, raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "filename": safe}


@app.delete("/api/studio/world/track")
def studio_world_track_delete(world_id: str, filename: str):
    from engine.studio.media_manager import delete_world_track_file
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    if not delete_world_track_file(w, filename):
        raise HTTPException(status_code=404, detail="Track not found")
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "deleted"}


@app.post("/api/studio/world/track/metadata")
def studio_world_track_metadata(body: StudioWorldTrackMetaBody):
    from engine.studio.media_manager import set_track_mood_tags
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = (body.world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        set_track_mood_tags(w, body.filename, list(body.mood_tags or []))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Track not found") from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok"}


@app.get("/api/studio/world/{world_id}")
def studio_get_world(world_id: str):
    from engine.studio.world_authoring import studio_world_payload, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        return studio_world_payload(w)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found")


# ══ GLOBAL LIBRARY ENDPOINTS ══════════════════════════════════════════════

class LibraryTechniqueBody(BaseModel):
    name: str
    description: str = ""
    cost: str = ""
    requirements: str = ""
    tags: List[str] = []


class LibraryTechniquePatchBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    cost: Optional[str] = None
    requirements: Optional[str] = None
    tags: Optional[List[str]] = None


class LibraryLinkBody(BaseModel):
    world_id: Optional[str] = None
    char_id: Optional[str] = None
    char_world: Optional[str] = None


class LibraryTrackPatchBody(BaseModel):
    name: Optional[str] = None
    tags: Optional[List[str]] = None


class StudioAnalystTechniqueBody(BaseModel):
    description: str = ""


_MODEL_PROVIDER_CHOICES = {"anthropic", "openai", "groq", "ollama"}


def _normalize_and_validate_model_assignments(task: str, raw_assignments: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_assignments, list) or not raw_assignments:
        raise ValueError("At least one assignment required")

    out: List[Dict[str, Any]] = []
    for i, raw in enumerate(raw_assignments):
        if not isinstance(raw, dict):
            raise ValueError(f"Assignment #{i + 1} must be an object")

        provider = str(raw.get("provider", "")).strip().lower()
        model = str(raw.get("model", "")).strip()
        if provider not in _MODEL_PROVIDER_CHOICES:
            raise ValueError(
                f"Assignment #{i + 1}: invalid provider '{provider}'. "
                f"Allowed: {', '.join(sorted(_MODEL_PROVIDER_CHOICES))}"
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

        out.append(
            {
                "provider": provider,
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
        )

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


@app.get("/api/library/techniques")
def library_list_techniques():
    from engine.library_ops import list_techniques
    return list_techniques()


@app.post("/api/library/techniques")
def library_create_technique(body: LibraryTechniqueBody):
    from engine.library_ops import create_technique
    try:
        return create_technique(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.patch("/api/library/techniques/{technique_id}")
def library_update_technique(technique_id: str, body: LibraryTechniquePatchBody):
    from engine.library_ops import update_technique
    try:
        return update_technique(technique_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/api/library/techniques/{technique_id}")
def library_delete_technique(technique_id: str, force: bool = False):
    from engine.library_ops import delete_technique
    try:
        return delete_technique(technique_id, force=force)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/techniques/{technique_id}/link")
def library_link_technique(technique_id: str, body: LibraryLinkBody):
    from engine.library_ops import link_technique
    try:
        return link_technique(
            technique_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/techniques/{technique_id}/unlink")
def library_unlink_technique(technique_id: str, body: LibraryLinkBody):
    from engine.library_ops import unlink_technique
    try:
        return unlink_technique(
            technique_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


class LibraryItemBody(BaseModel):
    name: str
    description: str = ""
    prompt_blurb: str = ""
    tags: List[str] = []
    slot: str = ""
    effects: str = ""
    attributes: Dict[str, Any] = {}
    stackable: bool = True
    default_qty: int = 1


class LibraryItemPatchBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    prompt_blurb: Optional[str] = None
    tags: Optional[List[str]] = None
    slot: Optional[str] = None
    effects: Optional[str] = None
    attributes: Optional[Dict[str, Any]] = None
    stackable: Optional[bool] = None
    default_qty: Optional[int] = None


@app.get("/api/library/items")
def library_list_items():
    from engine.library_ops import list_items
    return list_items()


@app.post("/api/library/items")
def library_create_item(body: LibraryItemBody):
    from engine.library_ops import create_item
    try:
        return create_item(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.patch("/api/library/items/{item_id}")
def library_update_item(item_id: str, body: LibraryItemPatchBody):
    from engine.library_ops import update_item
    try:
        return update_item(item_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/api/library/items/{item_id}")
def library_delete_item(item_id: str, force: bool = False):
    from engine.library_ops import delete_item
    try:
        return delete_item(item_id, force=force)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/items/{item_id}/link")
def library_link_item(item_id: str, body: LibraryLinkBody):
    from engine.library_ops import link_item
    try:
        return link_item(
            item_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/items/{item_id}/unlink")
def library_unlink_item(item_id: str, body: LibraryLinkBody):
    from engine.library_ops import unlink_item
    try:
        return unlink_item(
            item_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/items/{item_id}/icon")
async def library_post_item_icon(
    item_id: str,
    file: UploadFile = File(...),
):
    from engine.library_ops import save_item_icon

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    try:
        url = save_item_icon(item_id, data, file.filename or "")
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    ts = int(time.time_ns())
    return {"status": "uploaded", "image": f"{url}?t={ts}"}


@app.get("/api/library/items/{item_id}/icon")
def library_get_item_icon(item_id: str):
    from engine.library_ops import find_item_icon_path

    p = find_item_icon_path(item_id)
    if not p:
        raise HTTPException(status_code=404, detail="Icon not found")
    ext = p.suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, "application/octet-stream")
    return FileResponse(
        str(p),
        media_type=media,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/api/library/tracks")
def library_list_tracks():
    from engine.library_ops import list_tracks
    return list_tracks()


@app.post("/api/library/tracks")
async def library_create_track(
    file: UploadFile = File(...),
    name: str = Form(...),
    tags: str = Form(""),
):
    from engine.library_ops import create_track
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty audio file")
    if len(raw) > 80 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 80MB)")
    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
    try:
        return create_track(name, raw, file.filename or "track.mp3", tag_list)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.patch("/api/library/tracks/{track_id}")
def library_update_track(track_id: str, body: LibraryTrackPatchBody):
    from engine.library_ops import update_track
    try:
        return update_track(track_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/api/library/tracks/{track_id}")
def library_delete_track(track_id: str, force: bool = False):
    from engine.library_ops import delete_track
    try:
        return delete_track(track_id, force=force)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/tracks/{track_id}/link")
def library_link_track(track_id: str, body: LibraryLinkBody):
    from engine.library_ops import link_track
    try:
        return link_track(track_id, world_id=(body.world_id or "").strip().lower() or None)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/library/tracks/{track_id}/unlink")
def library_unlink_track(track_id: str, body: LibraryLinkBody):
    from engine.library_ops import unlink_track
    try:
        return unlink_track(track_id, world_id=(body.world_id or "").strip().lower() or None)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/studio/analyst/technique")
def studio_analyst_technique(body: StudioAnalystTechniqueBody):
    """Use AI to extract structured technique fields from a description."""
    from engine.studio_analyst import run_technique_analyst

    api_key = _studio_groq_override()
    return run_technique_analyst(body.description or "", api_key_override=api_key)


# ---------------------------------------------------------------------------
# Model routing settings
# ---------------------------------------------------------------------------

@app.get("/api/settings/models")
def get_model_settings():
    """Return current routing config for all tasks."""
    from engine.model_config import get_routing_config
    config = get_routing_config()
    return {
        task: {
            "assignments": [
                {
                    "provider": a.provider,
                    "model": a.model,
                    "max_tokens": a.max_tokens,
                    "temperature": a.temperature,
                }
                for a in chain.assignments
            ]
        }
        for task, chain in config.items()
    }


@app.post("/api/settings/models/{task}")
def update_task_model(task: str, payload: dict):
    """Update the model assignment for a specific task."""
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


# ---------------------------------------------------------------------------
# API key management (localhost only)
# ---------------------------------------------------------------------------

def _require_localhost(request: Request) -> None:
    """Reject requests from non-localhost clients for key management endpoints."""
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(status_code=403, detail="Key management only available from localhost")


@app.get("/api/keys")
async def get_key_status_route(request: Request):
    """Return masked status of all configured keys."""
    _require_localhost(request)
    from engine.keys import get_all_key_status
    return get_all_key_status()


@app.post("/api/keys/{key_name}")
async def update_key_route(key_name: str, payload: dict, request: Request):
    """Set or update an API key."""
    _require_localhost(request)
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


@app.delete("/api/keys/{key_name}")
async def delete_key_route(key_name: str, request: Request):
    """Clear an API key."""
    _require_localhost(request)
    from engine.keys import MANAGED_KEYS, clear_key

    if key_name not in MANAGED_KEYS:
        raise HTTPException(status_code=400, detail=f"Unknown key: {key_name}")

    clear_key(key_name)
    return {"status": "cleared", "key": key_name}


@app.post("/api/keys/test/all")
async def test_all_providers_route(request: Request):
    """Test all providers concurrently."""
    _require_localhost(request)
    from engine.provider_tests import test_all
    return await test_all()


@app.post("/api/keys/test/{provider}")
async def test_provider_route(provider: str, request: Request):
    """Test connection to a specific provider."""
    _require_localhost(request)
    from engine.provider_tests import test_anthropic, test_openai, test_groq, test_ollama

    tests = {
        "anthropic": test_anthropic,
        "openai": test_openai,
        "groq": test_groq,
        "ollama": test_ollama,
    }

    if provider not in tests:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")

    return await tests[provider]()


@app.post("/api/settings/models/{task}/reset")
def reset_task_model(task: str):
    """Reset a task's model config to the compiled default."""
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


# ---------------------------------------------------------------------------
# Token budget settings
# ---------------------------------------------------------------------------

@app.get("/api/settings/budget")
def get_budget_settings():
    """Return current token budget config."""
    from engine.model_config import load_budget_config
    budget = load_budget_config()
    return {
        "history_turns": budget.history_turns,
        "rag_max_tokens": budget.rag_max_tokens,
        "rag_min_score": budget.rag_min_score,
        "inject_inactive_memos": budget.inject_inactive_memos,
        "max_active_entities": budget.max_active_entities,
    }


@app.post("/api/settings/budget")
def update_budget_settings(payload: dict):
    """Update token budget config."""
    from engine.model_config import TokenBudgetConfig, save_budget_config
    import dataclasses
    known = {f.name for f in dataclasses.fields(TokenBudgetConfig)}
    filtered = {k: v for k, v in payload.items() if k in known}
    try:
        budget = TokenBudgetConfig(**filtered)
        save_budget_config(budget)
        return {"status": "saved"}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


# ---------------------------------------------------------------------------
# API key management (localhost only)
# ---------------------------------------------------------------------------

def _require_localhost(request: Request) -> None:
    """Reject requests from non-localhost clients for key management endpoints."""
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(status_code=403, detail="Key management only available from localhost")


@app.get("/api/keys")
async def get_key_status_route(request: Request):
    """Return masked status of all configured keys."""
    _require_localhost(request)
    from engine.keys import get_all_key_status
    return get_all_key_status()


@app.post("/api/keys/{key_name}")
async def update_key_route(key_name: str, payload: dict, request: Request):
    """Set or update an API key."""
    _require_localhost(request)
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


@app.delete("/api/keys/{key_name}")
async def delete_key_route(key_name: str, request: Request):
    """Clear an API key."""
    _require_localhost(request)
    from engine.keys import MANAGED_KEYS, clear_key

    if key_name not in MANAGED_KEYS:
        raise HTTPException(status_code=400, detail=f"Unknown key: {key_name}")

    clear_key(key_name)
    return {"status": "cleared", "key": key_name}


@app.post("/api/keys/test/all")
async def test_all_providers_route(request: Request):
    """Test all providers concurrently."""
    _require_localhost(request)
    from engine.provider_tests import test_all
    return await test_all()


@app.post("/api/keys/test/{provider}")
async def test_provider_route(provider: str, request: Request):
    """Test connection to a specific provider."""
    _require_localhost(request)
    from engine.provider_tests import test_anthropic, test_openai, test_groq, test_ollama

    tests = {
        "anthropic": test_anthropic,
        "openai": test_openai,
        "groq": test_groq,
        "ollama": test_ollama,
    }

    if provider not in tests:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")

    return await tests[provider]()