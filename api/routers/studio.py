from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel

from api.state import GAME_SESSION, get_groq_api_key_override
from api.validators import MAX_UPLOAD_BYTES, validate_char_id, validate_world_slug

router = APIRouter(tags=["studio"])

class StudioAnalystCharacterBody(BaseModel):
    seed: str = ""
    world_id: Optional[str] = None
    schema_fields: List[str] = []


class StudioAnalystWorldBody(BaseModel):
    seed: str = ""
    # Optional: Architect may run before the world folder exists / is named.
    world_id: Optional[str] = None


class StudioSeedFetchBody(BaseModel):
    seed: str = ""


class StudioWorldConfigBody(BaseModel):
    world_id: str
    mechanics: bool = False
    lore: bool = False


class StudioWorldSettingsBody(BaseModel):
    world_id: str
    world_name: Optional[str] = None
    system_directive: str = ""
    narrator_style: str = ""
    forbidden_words: List[str] = []
    terminology: Dict[str, str] = {}
    system_math: Optional[Dict[str, Any]] = None
    nce: Optional[Dict[str, Any]] = None
    resource_bars: Optional[List[str]] = None


class StudioWorldSchemaBody(BaseModel):
    world_id: str
    character_schema: List[Dict[str, Any]] = []


class StudioWorldPlayerTemplateBody(BaseModel):
    world_id: str
    player_template: Dict[str, Any] = {}


class StudioWorldTechniquesBody(BaseModel):
    world_id: str
    techniques: Dict[str, Any] = {}


class StudioWorldPatchBody(BaseModel):
    world_id: str
    patches: Any


class StudioCatalogVerifyBody(BaseModel):
    query: str = ""
    allowed_techniques: List[str] = []
    top_k: int = 5
    max_chars: int = 800


class LoreSectionInput(BaseModel):
    key: str = ""
    text: str = ""


class StudioWorldJsonLayerBody(BaseModel):
    world_id: str
    data: Any = {}


class StudioWorldLocationsBody(BaseModel):
    world_id: str
    locations: List[Dict[str, Any]] = []


class StudioWorldSecretsBody(BaseModel):
    world_id: str
    secrets: List[Dict[str, Any]] = []


class StudioWorldFactionsBody(BaseModel):
    world_id: str
    factions: List[Dict[str, Any]] = []


class StudioWorldStorylinesBody(BaseModel):
    world_id: str
    storylines: List[Dict[str, Any]] = []


class StudioWorldScenariosBody(BaseModel):
    world_id: str
    scenarios: List[Dict[str, Any]] = []


class StudioWorldHardRulesBody(BaseModel):
    world_id: str
    hard_rules: List[Any] = []


class StudioWorldSaveBody(BaseModel):
    world_id: str
    lore_chunks: List[Any] = []
    lore_sections: Optional[List[LoreSectionInput]] = None
    name: Optional[str] = None
    intro_message: Optional[str] = None


# Resolve nested models under `from __future__ import annotations` (uvicorn reload).
LoreSectionInput.model_rebuild()
StudioWorldSaveBody.model_rebuild()
StudioWorldLocationsBody.model_rebuild()
StudioWorldSecretsBody.model_rebuild()
StudioWorldFactionsBody.model_rebuild()
StudioWorldScenariosBody.model_rebuild()
StudioWorldHardRulesBody.model_rebuild()


class StudioWorldTrackMetaBody(BaseModel):
    world_id: str
    filename: str
    mood_tags: List[str] = []


class StudioCharacterSaveBody(BaseModel):
    world_id: str
    char_key: str
    character: Dict[str, Any]
    is_override: bool = False
    # A new card: never write over an existing one, take the next free key instead.
    create: bool = False


class StudioPersonaProvisionBody(BaseModel):
    world_id: str
    persona_id: str


class StudioCharacterUnlinkBody(BaseModel):
    world_id: str
    char_key: str


class StudioCharacterLinkBody(BaseModel):
    world_id: str
    char_key: str


class StudioCharacterStandaloneCloneBody(BaseModel):
    world_id: str
    char_key: str


class StudioCharacterDeleteBody(BaseModel):
    world_id: str
    char_key: str
    resolve: Optional[str] = None  # purge | decouple when deleting library card with world links


class StudioCharacterPromoteBody(BaseModel):
    world_id: str
    char_key: str
    new_char_id: Optional[str] = None


class StudioWorldDeleteBody(BaseModel):
    world_id: str


class StudioCharactersImportBody(BaseModel):
    entries: Any
    skip_existing: bool = True
    world_id: Optional[str] = None
    link_to_world: bool = False


class StudioBulkLinkBody(BaseModel):
    world_id: str
    ids: List[str] = []


class StudioAnalystTechniqueBody(BaseModel):
    description: str = ""


class StudioAnalystItemBody(BaseModel):
    description: str = ""


class StudioAnalystStatusBody(BaseModel):
    description: str = ""


class StudioProvisionAssetsBody(BaseModel):
    world_id: str
    techniques: List[Dict[str, Any]] = []
    items: List[Dict[str, Any]] = []
    enrich: bool = False


def _studio_groq_override() -> Optional[str]:
    return get_groq_api_key_override()


def _persist_studio_relationship_semantics(character: Dict[str, Any], *, world_id: str) -> None:
    """Mirror card triples onto world-scoped ``relations.memo``. Never writes the live save."""
    name = (character.get("name") or "").strip()
    if not name:
        return
    triples = character.get("relationship_triples")
    if not isinstance(triples, list):
        return
    wid = str(world_id or "standalone").strip().lower() or "standalone"
    from engine.memory_store import create_entity, set_relation

    for t in triples:
        if not isinstance(t, dict):
            continue
        pred = str(t.get("predicate") or "").strip()
        obj = str(t.get("object") or "").strip()
        if not pred or not obj:
            continue
        backstory = str(t.get("context") or t.get("memo") or "").strip() or None
        try:
            sub_id = create_entity(name, "character", world_id=wid)
            obj_id = create_entity(obj, "character", world_id=wid)
            set_relation(
                sub_id,
                pred,
                obj_id,
                memo=backstory,
                source="studio",
                session_id=None,
            )
        except Exception as ex:
            print(f"[studio] relationship backstory: {ex}")


@router.get("/characters")
def studio_list_characters():
    from engine.studio.library_manager import list_studio_characters
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    return list_studio_characters()


@router.get("/personas")
def studio_list_personas():
    from engine.studio.library_manager import list_personas
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    return list_personas()


@router.post("/persona/provision")
def studio_provision_persona_instance(body: StudioPersonaProvisionBody):
    from engine.studio.library_manager import provision_persona_world_instance
    from engine.studio.world_authoring import world_exists

    wid = body.world_id.strip().lower()
    pid = body.persona_id.strip()
    if not world_exists(wid):
        raise HTTPException(status_code=404, detail=f"World '{wid}' not found")
    try:
        return provision_persona_world_instance(wid, pid)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    except FileNotFoundError as ex:
        raise HTTPException(status_code=404, detail=str(ex)) from ex


@router.get("/world/{world_id}/persona-instances")
def studio_list_persona_instances(world_id: str):
    from engine.player_instance import list_persona_instances_for_world
    from engine.studio.world_authoring import world_exists

    wid = (world_id or "").strip().lower()
    if not world_exists(wid):
        raise HTTPException(status_code=404, detail=f"World '{wid}' not found")
    return {"world_id": wid, "instances": list_persona_instances_for_world(wid)}


@router.get("/character")
def studio_get_character(world_id: str, char_id: str):
    from engine.studio.library_manager import (
        character_link_mode,
        load_character,
        worlds_linked_to_character,
    )
    from engine.studio.world_authoring import world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{world_id}' not found")
    c = load_character(w, char_id)
    if not c:
        raise HTTPException(status_code=404, detail="Character not found")
    return {
        "world_id": w,
        "char_id": char_id,
        "character": c,
        "link_mode": character_link_mode(w, char_id),
        "linked_worlds": worlds_linked_to_character(char_id),
    }


@router.post("/character/save")
def studio_save_character(body: StudioCharacterSaveBody):
    from engine.studio.library_manager import save_studio_character, worlds_linked_to_character
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    raw_w = body.world_id.strip().lower()
    w = raw_w if raw_w == "standalone" else validate_world_slug(raw_w)
    if w and w != "standalone" and not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{body.world_id}' not found")
    key = validate_char_id(body.char_key or "")
    if body.create:
        from engine.studio.studio_character_import import allocate_unique_char_key

        key = allocate_unique_char_key(w, key)
    try:
        save_studio_character(w, key, dict(body.character), is_override=body.is_override)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World folder missing")
    for world in [w] if w and w != "standalone" else worlds_linked_to_character(key):
        mark_studio_dirty_if_active(GAME_SESSION, world)
    _persist_studio_relationship_semantics(dict(body.character), world_id=w)
    return {"status": "saved", "world_id": w, "char_key": key}

@router.post("/character/delete")
def studio_delete_character_endpoint(body: StudioCharacterDeleteBody):
    from engine.studio.library_manager import delete_studio_character

    try:
        out = delete_studio_character(
            body.world_id.strip().lower(),
            (body.char_key or "").strip(),
            resolve=body.resolve,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found") from None
    if out.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Character not found in this scope")
    return out


@router.post("/character/promote")
def studio_promote_character(body: StudioCharacterPromoteBody):
    from engine.studio.library_manager import promote_world_character_to_library
    from engine.studio.world_authoring import world_exists

    w = body.world_id.strip().lower()
    if w == "standalone" or not world_exists(w):
        raise HTTPException(status_code=404, detail="World not found")
    key = (body.char_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="char_key required")
    try:
        out = promote_world_character_to_library(w, key, new_char_id=body.new_char_id)
    except FileNotFoundError as ex:
        raise HTTPException(status_code=404, detail=str(ex)) from ex
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    return out


@router.post("/world/delete")
def studio_delete_world_endpoint(body: StudioWorldDeleteBody):
    from engine.studio.world_authoring import delete_world_folder, mark_studio_dirty_if_active

    wid = validate_world_slug(body.world_id)
    try:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
        delete_world_folder(wid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found") from None
    return {"status": "deleted", "world_id": wid}


@router.post("/character/link")
def studio_link_character(body: StudioCharacterLinkBody):
    from engine.studio.library_manager import link_character_to_world
    from engine.studio.world_authoring import world_exists, mark_studio_dirty_if_active

    w = body.world_id.strip().lower()
    if w == "standalone" or not world_exists(w):
        raise HTTPException(status_code=404, detail="World not found")
    key = (body.char_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="char_key required")
    try:
        out = link_character_to_world(w, key)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found") from None
    if out.get("status") == "linked":
        mark_studio_dirty_if_active(GAME_SESSION, w)
    return out


@router.post("/characters/import")
def studio_import_characters(body: StudioCharactersImportBody):
    from engine.library_ops import import_library_characters
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    wid = (body.world_id or "").strip().lower() or None
    if body.link_to_world and (not wid or wid == "standalone"):
        raise HTTPException(status_code=400, detail="world_id required when link_to_world is true")
    try:
        out = import_library_characters(
            body.entries,
            skip_existing=body.skip_existing,
            world_id=wid,
            link_to_world=body.link_to_world,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if wid and wid != "standalone" and (out.get("linked") or out.get("imported")):
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out


@router.post("/world/link-characters")
def studio_bulk_link_characters(body: StudioBulkLinkBody):
    from engine.library_ops import bulk_link_characters
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = bulk_link_characters(body.world_id, body.ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = body.world_id.strip().lower()
    if out.get("linked"):
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out


@router.post("/world/link-techniques")
def studio_bulk_link_techniques(body: StudioBulkLinkBody):
    from engine.library_ops import bulk_link_techniques
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = bulk_link_techniques(body.world_id, body.ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = body.world_id.strip().lower()
    if out.get("linked"):
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out


@router.post("/world/link-items")
def studio_bulk_link_items(body: StudioBulkLinkBody):
    from engine.library_ops import bulk_link_items
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = bulk_link_items(body.world_id, body.ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = body.world_id.strip().lower()
    if out.get("linked"):
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out


@router.post("/world/link-tracks")
def studio_bulk_link_tracks(body: StudioBulkLinkBody):
    from engine.library_ops import bulk_link_tracks
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = bulk_link_tracks(body.world_id, body.ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = body.world_id.strip().lower()
    if out.get("linked"):
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out


@router.post("/character/unlink")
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


@router.post("/character/standalone_clone")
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


@router.post("/analyst/seed-fetch")
def studio_analyst_seed_fetch(body: StudioSeedFetchBody):
    """Resolve https links in an Architect seed into article text. Does not call an LLM."""
    from engine.studio.seed_fetch import expand_seed_urls

    return expand_seed_urls(body.seed or "")


@router.post("/analyst/character")
def studio_analyst_character(body: StudioAnalystCharacterBody):
    from engine.studio.studio_analyst import run_character_analyst

    api_key = _studio_groq_override()
    return run_character_analyst(
        body.seed or "",
        (body.world_id or "").strip().lower() or None,
        list(body.schema_fields or []),
        api_key_override=api_key,
    )


@router.post("/analyst/world")
async def studio_analyst_world(body: StudioAnalystWorldBody):
    """Run off the event loop so ping/catalog stay responsive during a wiki crawl."""
    import asyncio

    from engine.studio.studio_analyst import run_world_analyst

    w = (body.world_id or "").strip().lower()
    if w:
        from engine.studio.world_authoring import world_exists

        if not world_exists(w):
            raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    # Access logs only fire when the response finishes. A wiki crawl can take minutes.
    print(
        f"[studio] architect/world start world_id={w or '-'} "
        f"seed_chars={len(body.seed or '')}",
        flush=True,
    )
    api_key = _studio_groq_override()
    out = await asyncio.to_thread(
        run_world_analyst,
        body.seed or "",
        w or None,
        api_key_override=api_key,
    )
    print(
        f"[studio] architect/world done world_id={w or '-'} "
        f"seed_error={bool(out.get('seed_error'))} "
        f"tech={len(out.get('suggested_techniques') or [])} "
        f"loc={len(out.get('suggested_locations') or [])} "
        f"char={len(out.get('suggested_characters') or [])}",
        flush=True,
    )
    return out


@router.post("/analyst/world/stream")
async def studio_analyst_world_stream(body: StudioAnalystWorldBody):
    """NDJSON progress while crawling/extracting; final line has phase=done and result."""
    import asyncio
    import json

    from fastapi.responses import StreamingResponse

    from engine.studio.studio_analyst import run_world_analyst

    w = (body.world_id or "").strip().lower()
    if w:
        from engine.studio.world_authoring import world_exists

        if not world_exists(w):
            raise HTTPException(status_code=404, detail=f"World '{w}' not found")

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    api_key = _studio_groq_override()

    def on_progress(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    async def worker() -> None:
        try:
            result = await asyncio.to_thread(
                run_world_analyst,
                body.seed or "",
                w or None,
                api_key_override=api_key,
                on_progress=on_progress,
            )
            await queue.put({"phase": "done", "result": result})
        except Exception as exc:
            await queue.put({"phase": "error", "message": str(exc) or "Architect failed"})

    async def event_stream():
        task = asyncio.create_task(worker())
        try:
            while True:
                item = await queue.get()
                yield json.dumps(item, ensure_ascii=False) + "\n"
                if item.get("phase") in ("done", "error"):
                    break
        finally:
            await task

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@router.post("/portrait")
async def studio_post_portrait(
    file: UploadFile = File(...),
    char_id: str = Form(...),
    world_id: str = Form(None),
):
    from engine.studio.media_manager import library_portraits_dir, detect_image_ext, remove_existing_portrait_variants
    from engine.studio.world_authoring import mark_studio_dirty_if_active
    from engine.authoring import WORLDS_DIR
    
    cid = validate_char_id(char_id)
    wid = (world_id or "").strip().lower()
    if wid and wid != "standalone":
        wid = validate_world_slug(wid)

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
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


@router.delete("/portrait")
def studio_delete_portrait(char_id: str, world_id: str = None):
    from engine.character_storage import (
        load_library_character,
        load_world_entry,
        save_library_character,
        save_world_override,
    )
    from engine.studio.media_manager import remove_existing_portrait_variants

    cid = validate_char_id(char_id)
    wid = (world_id or "").strip().lower()
    remove_existing_portrait_variants("standalone", cid)
    if isinstance(load_library_character(cid), dict):
        save_library_character(cid, {"portrait": ""})
    if wid and wid != "standalone":
        wid = validate_world_slug(wid)
        remove_existing_portrait_variants(wid, cid)
        entry = load_world_entry(wid, cid)
        if isinstance(entry, dict) and entry.get("is_override"):
            save_world_override(wid, cid, {"portrait": ""})
    return {"status": "cleared", "char_id": cid}


@router.get("/portrait")
def studio_get_portrait(char_id: str, world_id: str = None, size: str = None):
    from engine.studio.media_manager import find_portrait_path, resolve_image_for_response

    cid = validate_char_id(char_id)
    w = (world_id or "").strip().lower()
    p = find_portrait_path(w, cid)
    if not p:
        raise HTTPException(status_code=404, detail="Portrait not found")

    out = resolve_image_for_response(p, size=size)
    ext = out.suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, "application/octet-stream")
    return FileResponse(
        str(out),
        media_type=media,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@router.post("/world/cover")
async def studio_post_world_cover(
    file: UploadFile = File(...),
    world_id: str = Form(...),
):
    from engine.studio.media_manager import world_cover_dir
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = validate_world_slug(world_id)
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
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 10 MB)")
    wd = world_cover_dir(w)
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


@router.get("/world/cover")
def studio_get_world_cover(world_id: str, size: str = None):
    from engine.studio.media_manager import find_world_cover_path, resolve_image_for_response
    from engine.studio.world_authoring import world_exists

    w = validate_world_slug(world_id)
    if not world_exists(w):
        raise HTTPException(status_code=404, detail="World not found")
    p = find_world_cover_path(w)
    if not p or not p.is_file():
        return Response(status_code=204)
    out = resolve_image_for_response(p, size=size)
    ext = out.suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(ext, "image/png")
    return FileResponse(out, media_type=media)


@router.delete("/world/cover")
def studio_delete_world_cover(world_id: str):
    from engine.studio.media_manager import world_cover_dir
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = validate_world_slug(world_id)
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    wd = world_cover_dir(w)
    removed = False
    if wd.is_dir():
        for old in list(wd.iterdir()):
            if not old.is_file():
                continue
            try:
                old.unlink()
                removed = True
            except OSError:
                pass
    if removed:
        mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "removed": removed}


@router.post("/world/config")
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


@router.post("/world/settings")
def studio_world_settings(body: StudioWorldSettingsBody):
    from engine.studio.world_authoring import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    if body.world_name and str(body.world_name).strip():
        cfg["world_name"] = str(body.world_name).strip()
    cfg["system_directive"] = str(body.system_directive or "").strip()
    cfg["narrator_style"] = str(body.narrator_style or "").strip()
    cfg["forbidden_words"] = [str(x).strip() for x in (body.forbidden_words or []) if str(x).strip()]
    term = body.terminology if isinstance(body.terminology, dict) else {}
    cfg["terminology"] = {
        "magic_system": str(term.get("magic_system") or cfg.get("terminology", {}).get("magic_system") or "Abilities"),
        "ultimate_move": str(term.get("ultimate_move") or cfg.get("terminology", {}).get("ultimate_move") or "Ultimate"),
        "energy": str(term.get("energy") or cfg.get("terminology", {}).get("energy") or "Energy"),
    }
    if isinstance(body.system_math, dict):
        sm = dict(cfg.get("system_math") or {})
        for key in ("health_stat", "energy_stat", "base_max_health", "base_max_energy", "ability_tiers", "trait_overrides"):
            if key in body.system_math:
                sm[key] = body.system_math[key]
        if isinstance(body.system_math.get("damage_tiers"), dict):
            from engine.vitals_apply import damage_range

            tiers = dict(sm.get("damage_tiers") or {})
            for level in ("minor", "medium", "major"):
                span = damage_range(body.system_math["damage_tiers"].get(level))
                if span:
                    tiers[level] = list(span)
            sm["damage_tiers"] = tiers
        cfg["system_math"] = sm
    if isinstance(body.nce, dict):
        from engine.nce.models import NceConfig

        nce = dict(cfg.get("nce") or {})
        # Derived from the dataclass so a new tuning knob is editable the moment
        # it exists, rather than silently frozen at its default.
        for key in NceConfig.__dataclass_fields__:
            if key in body.nce:
                nce[key] = body.nce[key]
        cfg["nce"] = nce
    if body.resource_bars is not None:
        from engine.resource_bars import attach_bars_to_config

        attach_bars_to_config(cfg, body.resource_bars)
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "config": cfg}


@router.post("/world/player-template")
def studio_world_player_template(body: StudioWorldPlayerTemplateBody):
    from engine.studio.world_authoring import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    tpl = body.player_template if isinstance(body.player_template, dict) else {}
    cfg["player_template"] = tpl
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "config": cfg}


@router.post("/world/schema")
def studio_world_schema(body: StudioWorldSchemaBody):
    from engine.studio.world_authoring import load_config, mark_studio_dirty_if_active, save_config, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    from engine.studio.world_authoring import normalize_character_schema

    cfg["character_schema"] = normalize_character_schema(body.character_schema or [])
    save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "ok", "character_schema": cfg["character_schema"]}


@router.post("/world/techniques")
def studio_world_techniques(body: StudioWorldTechniquesBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists, write_techniques_file

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    tech = body.techniques if isinstance(body.techniques, dict) else {}
    write_techniques_file(w, tech)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "count": len(tech)}


@router.post("/world/technique-patches")
def studio_world_technique_patches(body: StudioWorldPatchBody):
    from engine.catalog_patches import merge_technique_patches
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        out = merge_technique_patches(w, body.patches)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", **out}


@router.post("/world/item-patches")
def studio_world_item_patches(body: StudioWorldPatchBody):
    from engine.catalog_patches import merge_item_patches
    from engine.studio.world_authoring import mark_studio_dirty_if_active, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        out = merge_item_patches(w, body.patches)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", **out}


@router.post("/world/{world_id}/catalog-verify")
def studio_world_catalog_verify(world_id: str, body: StudioCatalogVerifyBody):
    from engine.studio.catalog_verify import verify_world_catalog
    from engine.studio.world_authoring import world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    return verify_world_catalog(
        w,
        query=body.query,
        allowed_techniques=body.allowed_techniques,
        top_k=body.top_k,
        max_chars=body.max_chars,
    )


@router.post("/world/locations")
def studio_world_save_locations(body: StudioWorldLocationsBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_locations, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    rows = save_locations(w, list(body.locations or []))
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "locations": rows}


@router.post("/world/secrets")
def studio_world_save_secrets(body: StudioWorldSecretsBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_secrets, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    rows = save_secrets(w, list(body.secrets or []))
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "secrets": rows}


@router.post("/world/factions")
def studio_world_save_factions(body: StudioWorldFactionsBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_factions, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    rows = save_factions(w, list(body.factions or []))
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "factions": rows}


@router.post("/world/storylines")
def studio_world_save_storylines(body: StudioWorldStorylinesBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_storylines, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    rows = save_storylines(w, list(body.storylines or []))
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "storylines": rows}


@router.post("/world/scenarios")
def studio_world_save_scenarios(body: StudioWorldScenariosBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_scenarios, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    rows = save_scenarios(w, list(body.scenarios or []))
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "scenarios": rows}


@router.post("/world/hard-rules")
def studio_world_save_hard_rules(body: StudioWorldHardRulesBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_hard_rules, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    rows = save_hard_rules(w, list(body.hard_rules or []))
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved", "hard_rules": rows}


@router.post("/world/save")
def studio_world_save(body: StudioWorldSaveBody):
    from engine.studio.world_authoring import (
        load_config,
        mark_studio_dirty_if_active,
        merge_world_lore_chunks,
        merge_world_lore_sections,
        save_config,
        world_exists,
    )

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    if body.lore_sections:
        sections = {
            str(s.key or "").strip(): str(s.text or "")
            for s in body.lore_sections
            if str(getattr(s, "key", "") or "").strip()
        }
        merge_world_lore_sections(w, sections, intro_message=body.intro_message)
    elif body.lore_chunks or body.intro_message is not None:
        merge_world_lore_chunks(w, list(body.lore_chunks), intro_message=body.intro_message)
    if body.name and str(body.name).strip():
        cfg = load_config(w)
        cfg["world_name"] = str(body.name).strip()
        save_config(w, cfg)
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved"}


@router.post("/world/world-lore")
def studio_world_save_lore(body: StudioWorldJsonLayerBody):
    from engine.studio.world_authoring import mark_studio_dirty_if_active, save_world_lore_bundle, world_exists

    w = body.world_id.strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        save_world_lore_bundle(w, body.data)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    mark_studio_dirty_if_active(GAME_SESSION, w)
    return {"status": "saved"}


@router.post("/world/track/upload")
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


@router.delete("/world/track")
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


@router.post("/world/track/metadata")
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


@router.get("/world/{world_id}")
def studio_get_world(world_id: str):
    from engine.studio.world_authoring import studio_world_payload, world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        return studio_world_payload(w)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found")


@router.get("/world/{world_id}/lint")
def studio_lint_world(world_id: str):
    from engine.studio.world_linter import lint_world
    from engine.studio.world_authoring import world_exists

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    try:
        return lint_world(w)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="World not found") from None


@router.get("/world/{world_id}/export")
def studio_export_world(world_id: str):
    import tempfile
    from engine.studio.world_authoring import load_config, world_exists
    from engine.studio.world_bundle import export_world_bundle

    w = (world_id or "").strip().lower()
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    cfg = load_config(w)
    label = str(cfg.get("world_name") or w).strip() or w
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", label).strip("_") or w
    with tempfile.NamedTemporaryFile(suffix=".etw", delete=False) as tmp:
        out = Path(tmp.name)
    try:
        export_world_bundle(w, out)
    except Exception as ex:
        out.unlink(missing_ok=True)
        if isinstance(ex, FileNotFoundError):
            raise HTTPException(status_code=404, detail="World not found") from None
        if isinstance(ex, ValueError):
            raise HTTPException(status_code=413, detail=str(ex)) from ex
        raise HTTPException(status_code=500, detail=f"Export failed: {ex}") from ex
    return FileResponse(
        str(out),
        media_type="application/zip",
        filename=f"{safe_name}.etw",
        background=BackgroundTask(out.unlink, missing_ok=True),
    )


@router.post("/world/import")
async def studio_import_world(
    file: UploadFile = File(...),
    target_world_id: Optional[str] = Form(None),
    overwrite: bool = Form(False),
):
    import tempfile
    from engine.studio.world_bundle import MAX_WORLD_BUNDLE, import_world_bundle

    if not file.filename or not str(file.filename).lower().endswith(".etw"):
        raise HTTPException(status_code=400, detail="Upload a .etw world archive")
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".etw", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            size = 0
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_WORLD_BUNDLE:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File too large (max {MAX_WORLD_BUNDLE // 1024**2} MB)",
                    )
                tmp.write(chunk)
        out = import_world_bundle(
            tmp_path,
            target_world_id=(target_world_id or "").strip() or None,
            overwrite_world=bool(overwrite),
        )
    except HTTPException:
        raise
    except FileExistsError as ex:
        raise HTTPException(status_code=409, detail=f"World '{ex}' already exists") from ex
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    except Exception as ex:
        raise HTTPException(status_code=500, detail=f"Import failed: {ex}") from ex
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
    return out


@router.post("/analyst/technique")
def studio_analyst_technique(body: StudioAnalystTechniqueBody):
    """Use AI to extract structured technique fields from a description."""
    from engine.studio.studio_analyst import run_technique_analyst

    api_key = _studio_groq_override()
    return run_technique_analyst(body.description or "", api_key_override=api_key)


@router.post("/analyst/item")
def studio_analyst_item(body: StudioAnalystItemBody):
    """Use AI to extract structured item fields from a description."""
    from engine.studio.studio_analyst import run_item_analyst

    api_key = _studio_groq_override()
    return run_item_analyst(body.description or "", api_key_override=api_key)


@router.post("/analyst/status")
def studio_analyst_status(body: StudioAnalystStatusBody):
    """Use AI to extract structured status-effect fields from a description."""
    from engine.studio.studio_analyst import run_status_analyst

    api_key = _studio_groq_override()
    return run_status_analyst(body.description or "", api_key_override=api_key)


@router.post("/provision_assets")
def studio_provision_assets(body: StudioProvisionAssetsBody):
    """Create library techniques/items from Architect suggestions and link to a world."""
    from engine.studio.world_authoring import provision_world_assets, world_exists

    w = (body.world_id or "").strip().lower()
    if not w:
        raise HTTPException(status_code=400, detail="world_id required")
    if not world_exists(w):
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    api_key = _studio_groq_override()
    try:
        return provision_world_assets(
            w,
            techniques=body.techniques or [],
            items=body.items or [],
            enrich=bool(body.enrich),
            api_key_override=api_key,
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"World '{w}' not found")
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))
