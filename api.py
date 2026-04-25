from fastapi import FastAPI, HTTPException, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from typing import Any, Dict, List, Optional, Union
from datetime import datetime
import os
import sys
import json

import requests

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
    try:
        from engine.memory_store import _connect, ensure_memory_schema

        _mc = _connect()
        try:
            ensure_memory_schema(_mc)
        finally:
            _mc.close()
    except Exception as ex:
        print(f"[memory] schema init: {ex}")


@app.on_event("startup")
def _migrate_library():
    try:
        from engine.library_ops import ensure_library, run_library_migration
        ensure_library()
        run_library_migration()
    except Exception as ex:
        print(f"[library] migration failed: {ex}")
    try:
        from engine.studio_ops import migrate_characters_to_library
        migrate_characters_to_library()
    except Exception as ex:
        print(f"[migration] Character migration failed: {ex}")

        ensure_library()
        run_library_migration()
    except Exception as ex:
        print(f"[library] migration error: {ex}")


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




class MemoryStressTestRequest(BaseModel):
    fact_text: str
    query_text: str
    noise_turns: int = 50

@app.post("/api/system/memory-dementia-test")
def memory_stress_test(req: MemoryStressTestRequest) -> Dict[str, Any]:
    import uuid
    import time
    import json
    from engine.state_manager import StateManager
    from engine.context import create_context
    from engine.memory_router import run_post_turn_memory
    from engine.memory_retrieval import retrieve_memory_context
    from engine.memory_store import delete_session_memory, fetch_all_episodic_for_keywords, load_embedding_blob
    from engine.memory_embedding import embed_text, cosine_similarity

    def mock_ask_fn(response_text: str):
        def fn(user_p, sys_p, **kwargs):
            return response_text, 100, 20, "ok"
        return fn

    session_id = f"true_rag_{uuid.uuid4().hex[:8]}"
    sm = StateManager(world_name="jjk")
    context = create_context(sm, characters=[sm.get_character("maki")], user_character="maki")
    
    # 1. Force Embeddings ON
    context["memory_embeddings_enabled"] = True
    rag_cfg = sm.config.get("rag", {})
    embed_model = rag_cfg.get("embedding_model", "nomic-embed-text:latest")
    embed_url = rag_cfg.get("ollama_url", "http://127.0.0.1:11434")

    # 1. Real AI Extraction — Use the engine to see what it actually 'hears' in your secret
    from engine.chat import get_engine
    import traceback
    
    ask_llm, _ = get_engine(context)
    
    # We use a refined extraction prompt to get the JSON memory block
    from engine.memory_router import _tier_prompt
    sys_p, user_p = _tier_prompt("A", "Tell me a secret.", req.fact_text, "Main Hall", "Scott, Maki")
    
    try:
        raw_extraction, _, _, _ = ask_llm(user_p, system=sys_p, temperature=0.0)
        from engine.memory_router import _extract_json_object
        extract_json = _extract_json_object(raw_extraction) or {"episodic": req.fact_text, "semantic": [], "significant": False}
    except Exception as e:
        print(f"Extraction Error: {e}")
        extract_json = {"episodic": req.fact_text, "semantic": [], "significant": False}
    
    start_total = time.time()
    
    import random
    total_turns = req.noise_turns + 1
    fact_index = random.randint(1, total_turns)
    
    noise_pool = [
        "The training hall is quiet today.",
        "A cool breeze blows through the open window.",
        "The sound of distant footsteps echoes in the corridor.",
        "Maki's spear glints under the afternoon sun.",
        "The smell of old parchment and dust filled the library.",
        "Birds chirp rhythmically in the branch outside.",
        "Shadows lengthen as the day slowly fades away.",
        "Someone left a half-empty cup of tea on the table."
    ]

    fact_ask = mock_ask_fn(json.dumps(extract_json))
    noise_turns_list = []

    for i in range(1, total_turns + 1):
        if i == fact_index:
            noise_turns_list.append(req.fact_text)
            run_post_turn_memory(
                context, 
                "Tell me a secret.", 
                req.fact_text, 
                fact_ask, 
                session_id=session_id, 
                world_id="jjk", 
                turn_number=i, 
                user_character="maki"
            )
        else:
            n_text = noise_pool[i % len(noise_pool)]
            noise_turns_list.append(n_text)
            noise_ask = mock_ask_fn(json.dumps({"episodic": n_text, "semantic": [], "significant": False}))
            run_post_turn_memory(
                context,
                "Talk about something else.",
                n_text,
                noise_ask,
                session_id=session_id,
                world_id="jjk",
                turn_number=i,
                user_character="maki"
            )

    # 3. Vector Analysis computation for reporting matching
    q_vec = embed_text(req.query_text, embed_model, embed_url)
    top_matches = []
    
    if q_vec:
        episodic_rows = fetch_all_episodic_for_keywords(session_id, max_rows=800)
        scores = []
        for row in episodic_rows:
            rdict = dict(row)
            emb = load_embedding_blob(rdict.get("embedding"))
            text = rdict.get("content", "")
            if emb:
                sim = cosine_similarity(q_vec, emb)
                scores.append((sim, text, rdict.get("turn_number")))
                
        scores.sort(key=lambda x: x[0], reverse=True)
        top_matches = [{"score": round(sim, 4), "text": txt, "turn": t} for sim, txt, t in scores[:3]]

    # 5. Native Retrieval Phase
    start_retrieval = time.time()
    mem_block, mech_block, debug = retrieve_memory_context(
        session_id=session_id,
        world_id="jjk",
        user_input=req.query_text,
        scene="Main Hall",
        characters=context["characters"],
        history=[],
        max_tokens_budget=500,
        use_embeddings=True 
    )
    retrieval_latency = time.time() - start_retrieval

    # 6. LLM Generation
    from engine.chat import get_engine
    import traceback
    ask_llm, _ = get_engine(context)
    
    # Enhanced prompt for Cross-Section Recall
    sys_prompt = (
        "You are a high-fidelity diagnostic assistant for a Roleplay Engine memory stress test.\n"
        "GOAL: Prove that the RAG (Retrieval Augmented Generation) logic can find a needle in a haystack.\n"
        "INSTRUCTIONS:\n"
        "- Scan BOTH the [EPISODIC] and [SEMANTIC] sections of the provided context.\n"
        "- The [SEMANTIC] section contains extracted entity relationships (triples).\n"
        "- Answer the query precisely. If the data is present in ANY section, you must retrieve it.\n"
        "- If and only if the memory context is completely void of relevant data, say 'I CANNOT RECALL'."
    )
    prompt = f"{mem_block}\n\nQuestion: {req.query_text}"
    
    try:
        llm_answer, _, _, _ = ask_llm(prompt, system=sys_prompt)
    except Exception as e:
        llm_answer = f"ERROR invoking LLM: {str(e)}\n{traceback.format_exc()}"

    success = req.fact_text[:10].lower() in mem_block.lower() or any(score["score"] > 0.50 for score in top_matches if req.fact_text[:10].lower() in score["text"].lower())

    delete_session_memory(session_id)
    
    return {
        "success": success,
        "latency_ms": round((time.time() - start_total) * 1000, 2),
        "retrieval_latency_ms": round(retrieval_latency * 1000, 2),
        "top_matches": top_matches,
        "context_block": mem_block,
        "debug": debug,
        "extracted_relationships": extract_json["semantic"],
        "first_turn": req.fact_text,
        "last_turn": noise_turns_list[-1] if noise_turns_list else req.fact_text,
        "noise_turns": req.noise_turns,
        "fact_turn_index": fact_index,
        "llm_answer": llm_answer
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
    # balanced | romance | slice | tactical
    rp_style: Optional[str] = "balanced"
    use_inventory: Optional[bool] = None
    # Strip RAG / dialogue bank / heavy world rules for 1:1 persona-focused runs
    persona_only: Optional[bool] = None
    # Optional persona to seed into semantic memory.
    persona_id: Optional[str] = None
    # Standalone sessions do not load authored world rules.
    standalone: Optional[bool] = False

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
    stats_patch: Optional[Dict[str, int]] = None


class ImportTextBody(BaseModel):
    description: str
    world_id: str
    char_id: Optional[str] = None


class InferencePrefsBody(BaseModel):
    narration_temperature: Optional[float] = None
    decision_temperature: Optional[float] = None
    failure_temperature: Optional[float] = None
    top_p: Optional[float] = None
    model: Optional[str] = None


class SessionUIPrefsBody(BaseModel):
    inference: Optional[InferencePrefsBody] = None
    groq_api_key: Optional[str] = None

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


@app.post("/api/reset")
def reset_game():
    """Wipe the current session so the frontend can start fresh."""
    GAME_SESSION.clear()
    return {"status": "reset"}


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

@app.post("/api/init")
def init_game(req: InitRequest):
    standalone_mode = bool(req.standalone)
    target_world = (req.world or "standalone").strip().lower() or "standalone"
    if standalone_mode:
        target_world = "standalone"
        try:
            from engine.studio_ops import ensure_standalone_world

            ensure_standalone_world()
        except Exception:
            pass

    state = StateManager(world_name=target_world)
    if not standalone_mode and not state.world_rules:
        raise HTTPException(status_code=404, detail="World not found")
    if standalone_mode:
        state.world_rules = {}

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
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""

    if req.persona_id:
        from engine.studio_ops import find_persona_by_id

        found = find_persona_by_id(req.persona_id)
        if not found:
            raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")
        GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
        _inject_persona_bootstrap(GAME_SESSION["context"], found.get("character") or {})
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
    _sync_ui_prefs_into_context()
    try:
        from engine.memory_router import resolve_memory_router_tier, resolve_memory_embeddings_enabled

        GAME_SESSION["context"]["memory_router_tier"] = resolve_memory_router_tier(
            req.mode, os.getenv("MEMORY_ROUTER_TIER")
        )
        GAME_SESSION["context"]["memory_embeddings_enabled"] = resolve_memory_embeddings_enabled(state.config)
    except Exception:
        pass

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


@app.post("/api/import/card")
async def import_character_card(
    file: UploadFile = File(...),
    world_id: str = Form(...),
    char_id: Optional[str] = Form(None),
    overwrite: Union[bool, str] = Form(False),
):
    """Ingest a SillyTavern V1 JSON or V2/V3 PNG character card into worlds/<world_id>/."""
    from engine.card_ingestor import CharacterExistsError, ingest_card
    from engine.card_parser import CardParseError

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload — choose a PNG or JSON card file.")
    wid = world_id.strip().lower()
    cid = (char_id or "").strip().lower() or None
    try:
        out = ingest_card(raw, wid, char_id=cid, overwrite=_form_bool(overwrite))
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CharacterExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "success": True,
        "char_id": out["char_id"],
        "character": out["character"],
        "warnings": out.get("warnings") or [],
    }


@app.post("/api/import/text")
def import_character_text(body: ImportTextBody):
    """LLM-structured plain text → same pipeline as /api/import/card."""
    from engine.card_ingestor import CharacterExistsError, LLMIngestionError, ingest_from_text
    from engine.card_parser import CardParseError

    api_key = GAME_SESSION.get("groq_api_key_override")
    if isinstance(api_key, str):
        api_key = api_key.strip() or None
    else:
        api_key = None
    wid = body.world_id.strip().lower()
    cid = (body.char_id or "").strip().lower() or None
    try:
        out = ingest_from_text(
            body.description,
            wid,
            char_id=cid,
            api_key=api_key,
        )
    except LLMIngestionError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CharacterExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "success": True,
        "char_id": out["char_id"],
        "character": out["character"],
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


_LORE_CATEGORY = {
    "physics": "Lore",
    "soul": "Religion & soul",
    "vows": "Religion & vows",
    "advanced_operations": "History & ops",
    "barriers": "Locations & barriers",
    "phenomena": "History & phenomena",
    "locations": "Locations",
}


@app.get("/api/world_lore")
def get_world_lore(world: str = "jjk"):
    """Browsable encyclopedia entries from worlds/<world>/world.json (string fields)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worlds", world.strip().lower(), "world.json")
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
        title = str(key).replace("_", " ").strip() or key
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
        os.path.dirname(os.path.abspath(__file__)), "worlds", world.strip().lower(), "characters.json"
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
        if body.stats_patch:
            for raw_k, raw_v in body.stats_patch.items():
                k = str(raw_k).strip()
                if not k:
                    continue
                try:
                    stats[k] = int(raw_v)
                except (TypeError, ValueError):
                    continue

    try:
        prev_mem = ctx.get("memory_session_id")
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=GAME_SESSION.get("turn_log", []),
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


@app.post("/api/turn")
def play_turn(req: TurnRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")

    if GAME_SESSION.get("studio_dirty"):
        try:
            from engine.studio_ops import reload_game_session_state_from_disk

            reload_game_session_state_from_disk(GAME_SESSION)
        except Exception as ex:
            print(f"[studio] reload after disk edit failed: {ex}")

    _sync_ui_prefs_into_context()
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
        ctx = GAME_SESSION["context"]
        prev_mem = ctx.get("memory_session_id")
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=GAME_SESSION.get("turn_log", [])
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
        turn_data["session_id"] = sid
    except Exception as e:
        print(f"[API] Auto-save error: {e}")
        
    return turn_data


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
        turn_log=GAME_SESSION.get("turn_log", [])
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
    if isinstance(ctx_data.get("inference"), dict):
        context["inference"] = ctx_data["inference"]
    if "persona_id" in ctx_data:
        context["persona_id"] = ctx_data.get("persona_id")
    if "standalone" in ctx_data:
        context["standalone"] = bool(ctx_data.get("standalone"))
    if "standalone_world_context" in ctx_data:
        context["standalone_world_context"] = ctx_data.get("standalone_world_context")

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

    GAME_SESSION["context"] = context
    GAME_SESSION["turn_log"] = session_data.get("turn_log", [])
    GAME_SESSION["session_id"] = req.session_id
    GAME_SESSION["session_label"] = meta.get("label", "")
    _sync_ui_prefs_into_context()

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

@app.post("/api/studio/character/unlink")
def studio_unlink_character(body: StudioCharacterUnlinkBody):
    from engine.studio_ops import unlink_character, world_exists, mark_studio_dirty_if_active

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
    char_id: str = Form(...),
    world_id: str = Form(None),
):
    from engine.studio_ops import mark_studio_dirty_if_active, library_portraits_dir
    from engine.authoring import WORLDS_DIR
    
    cid = (char_id or "").strip()
    wid = (world_id or "").strip().lower()

    if not cid:
        raise HTTPException(status_code=400, detail="char_id required")

    data = await file.read()
    ext = ".png"
    fn = file.filename or ""
    if "." in fn:
        maybe_ext = fn[fn.rfind(".") :].lower()
        if maybe_ext in (".png", ".jpg", ".jpeg", ".webp"):
            ext = maybe_ext
            
    if wid and wid != "standalone":
        from engine.studio_ops import world_exists
        if not world_exists(wid):
            raise HTTPException(status_code=404, detail="World not found")
        p_dir = WORLDS_DIR / wid / "portraits"
        p_dir.mkdir(parents=True, exist_ok=True)
        dest = p_dir / f"{cid}{ext}"
        with open(dest, "wb") as f:
            f.write(data)
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    else:
        p_dir = library_portraits_dir()
        dest = p_dir / f"{cid}{ext}"
        with open(dest, "wb") as f:
            f.write(data)

    return {"status": "uploaded", "portrait_url": f"/api/studio/portrait?char_id={cid}" + (f"&world_id={wid}" if wid and wid != "standalone" else "")}


@app.get("/api/studio/portrait")
def studio_get_portrait(char_id: str, world_id: str = None):
    from engine.studio_ops import find_portrait_path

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
    }.get(ext, "application/octet-stream")
    return FileResponse(str(p), media_type=media)


@app.post("/api/studio/world/cover")
async def studio_post_world_cover(
    file: UploadFile = File(...),
    world_id: str = Form(...),
):
    from engine.studio_ops import mark_studio_dirty_if_active, world_cover_dir, world_exists

    w = (world_id or "").strip().lower()
    if not w:
        raise HTTPException(status_code=400, detail="world_id required")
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
    from engine.studio_ops import find_world_cover_path, world_exists

    w = (world_id or "").strip().lower()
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