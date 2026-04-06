from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from typing import Any, Optional
from datetime import datetime
import os
import sys
import json

# Ensure engine is in path
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine"))

from engine.state_manager import StateManager
from engine.context import (
    create_context,
    save_session,
    load_session,
    list_sessions,
    delete_session,
    export_session,
    import_session,
    get_active_character,
)
from engine.chat import process_turn
from engine.universe_manager import sync_character_progression, record_global_event, get_universe_state
from engine import authoring as world_authoring

app = FastAPI()


@app.on_event("startup")
def _migrate_legacy_saves_to_sqlite():
    try:
        from engine.session_store import import_legacy_json_files

        n = import_legacy_json_files()
        if n:
            print(f"[sessions] Imported {n} legacy JSON save(s) into SQLite ({n} new row(s)).")
    except Exception as ex:
        print(f"[sessions] Legacy import skipped: {ex}")


# Allow frontend to talk to backend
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
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global session — fine for single-player local use.
GAME_SESSION = {}
GLOBAL_STATUS = {"groq": "ACTIVE", "reset_time": ""}

class InitRequest(BaseModel):
    world: str = "jjk"
    mode: str = "api"
    characters: list[str]
    user_character: str
    scene: str
    session_label: Optional[str] = None
    # off | moderate | aggressive — saves prompt tokens (see system_runtime.token_economy in config)
    token_economy_preset: Optional[str] = None
    # balanced | romance | slice | tactical
    rp_style: Optional[str] = "balanced"
    use_inventory: Optional[bool] = None

class TurnRequest(BaseModel):
    user_input: str


class CharacterPatchBody(BaseModel):
    """Direct edits to simulation truth (HP/CE/presence)."""

    name: str
    hp: Optional[int] = None
    max_hp: Optional[int] = None
    energy: Optional[int] = None
    max_energy: Optional[int] = None
    present: Optional[bool] = None

class SaveRequest(BaseModel):
    label: Optional[str] = None

class LoadRequest(BaseModel):
    session_id: str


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


@app.post("/api/reset")
def reset_game():
    """Wipe the current session so the frontend can start fresh."""
    GAME_SESSION.clear()
    return {"status": "reset"}

@app.post("/api/init")
def init_game(req: InitRequest):
    state = StateManager(world_name=req.world)
    if not state.world_rules:
        raise HTTPException(status_code=404, detail="World not found")

    active_chars =[]
    for name in req.characters:
        char_data = state.get_character(name)
        if char_data: active_chars.append(char_data)

    user_char_data = state.get_character(req.user_character)
    if user_char_data and user_char_data not in active_chars:
        active_chars.append(user_char_data)

    GAME_SESSION["context"] = create_context(
        state_manager=state,
        characters=active_chars,
        user_character=req.user_character,
        scene=req.scene,
        mode=req.mode,
        token_economy_preset=req.token_economy_preset,
        rp_style=req.rp_style or "balanced",
        use_inventory=req.use_inventory,
    )
    GAME_SESSION["turn_log"] = []
    GAME_SESSION["session_id"] = None
    GAME_SESSION["session_label"] = req.session_label or None
    
    return {
        "status": "success",
        "message": "Engine initialized",
        "characters": active_chars,
        "config": state.config,
        "turn_count": 0,
        "world_state": GAME_SESSION["context"].get("world_state") or "",
        "chrono": GAME_SESSION["context"].get("chrono") or {},
        "global_inventory": GAME_SESSION["context"].get("global_inventory") or [],
    }


@app.get("/api/worlds")
def list_worlds():
    """World folders that have a config.json (playable or authorable)."""
    return {"worlds": world_authoring.list_world_ids()}


@app.post("/api/authoring/create-world")
def authoring_create_world(body: AuthoringCreateWorld):
    """
    Create worlds/<slug>/ with config.json, world.json, empty characters/techniques,
    starter examples.json, and universe.json. Pure JSON — no LLM.
    """
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worlds", body.world_slug)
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
    return {"status": "saved", "world": body.world, "count": n}


@app.get("/api/world_config")
def get_world_config(world: str = "jjk"):
    """Returns the world's config.json for frontend UI configuration."""
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worlds", world, "config.json")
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
    # Setup roster must stay instant and should not depend on retriever bootstrap.
    state = StateManager(world_name=world, enable_retriever=False)
    if not state.characters:
        raise HTTPException(status_code=404, detail=f"No characters found for world '{world}'")
    
    roster_names = [char_data["name"] for char_data in state.characters.values()]
    return {"roster": roster_names}


@app.get("/api/tracks")
def get_tracks(world: str = "jjk"):
    """Fetches a list of available music tracks for the requested world."""
    tracks_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worlds", world, "tracks")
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
    meta_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worlds", world, "tracks", "metadata.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[API] Error loading music metadata: {e}")
            return {}
    return {}


@app.get("/api/api_status")
def get_api_status():
    """Returns the current status of the AI API (Groq)."""
    return GLOBAL_STATUS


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

    try:
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=GAME_SESSION.get("turn_log", []),
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
    except Exception as ex:
        print(f"[API] patch_character save warning: {ex}")

    return {
        "status": "patched",
        "characters": ctx["characters"],
        "world_state": ctx.get("world_state") or "",
    }


@app.post("/api/turn")
def play_turn(req: TurnRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
        
    turn_data = process_turn(req.user_input, GAME_SESSION["context"])
    
    # Update global API status
    if "api_status" in turn_data:
        GLOBAL_STATUS["groq"] = turn_data["api_status"]

    if "error" in turn_data:
        return {"error": turn_data["error"]}
    
    # Append to turn log for persistence & history
    turn_entry = {
        "turn": GAME_SESSION["context"].get("turn_count", 0),
        "user_input": req.user_input,
        "panels": turn_data.get("panels", []),
        "scene": turn_data.get("scene", ""),
        "timestamp": datetime.now().isoformat()
    }
    GAME_SESSION.setdefault("turn_log", []).append(turn_entry)
    
    # Auto-save after every turn
    try:
        sid = save_session(
            GAME_SESSION["context"],
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=GAME_SESSION.get("turn_log", [])
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        turn_data["session_id"] = sid
    except Exception as e:
        print(f"[API] Auto-save error: {e}")
        
    return turn_data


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


@app.post("/api/save")
def manual_save(req: SaveRequest):
    """Manual save with optional label update."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    
    if req.label:
        GAME_SESSION["session_label"] = req.label
    
    sid = save_session(
        GAME_SESSION["context"],
        session_id=GAME_SESSION.get("session_id"),
        label=GAME_SESSION.get("session_label"),
        turn_log=GAME_SESSION.get("turn_log", [])
    )
    if not GAME_SESSION.get("session_id"):
        GAME_SESSION["session_id"] = sid
    
    return {"status": "saved", "session_id": sid}


@app.post("/api/load")
def load_game(req: LoadRequest):
    """Load a saved session and rebuild the engine context."""
    session_data = load_session(req.session_id)
    if not session_data:
        raise HTTPException(status_code=404, detail="Session not found")
    
    meta = session_data.get("metadata", {})
    ctx_data = session_data.get("context", {})
    
    # Rebuild state manager from the saved world
    state = StateManager(world_name=meta.get("world", "jjk"))
    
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

    GAME_SESSION["context"] = context
    GAME_SESSION["turn_log"] = session_data.get("turn_log", [])
    GAME_SESSION["session_id"] = req.session_id
    GAME_SESSION["session_label"] = meta.get("label", "")
    
    return {
        "status": "loaded",
        "metadata": meta,
        "characters": context["characters"],
        "scene": context["scene"],
        "turn_count": context["turn_count"],
        "turn_log": GAME_SESSION["turn_log"],
        "config": state.config,
        "world_state": context.get("world_state") or "",
        "event_log": event_log_restored,
        "chrono": context.get("chrono") or {},
        "global_inventory": context.get("global_inventory") or [],
    }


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
            label = str(ev.get("description") or "event")[:80]
        else:
            label = str(ev)[:80] if ev is not None else "event"
        nodes.append({"id": eid, "label": label, "kind": "event"})
        edges.append({"id": f"e:scene:{eid}", "source": "scene:current", "target": eid, "label": "timeline"})

    return {
        "world": world,
        "nodes": nodes,
        "edges": edges,
    }