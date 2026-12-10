from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from api.state import GAME_SESSION

router = APIRouter(tags=["library"])

class LibraryTechniqueBody(BaseModel):
    id: Optional[str] = None
    name: str
    description: str = ""
    cost: str = ""
    requirements: str = ""
    tags: List[str] = []
    icon_name: str = ""
    mechanics: Optional[dict] = None

class LibraryTechniquePatchBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    cost: Optional[str] = None
    requirements: Optional[str] = None
    tags: Optional[List[str]] = None
    icon_name: Optional[str] = None
    mechanics: Optional[dict] = None

class LibraryLinkBody(BaseModel):
    world_id: Optional[str] = None
    char_id: Optional[str] = None
    char_world: Optional[str] = None

class LibraryBulkImportBody(BaseModel):
    entries: Any
    skip_existing: bool = True


class LibraryTrackPatchBody(BaseModel):
    name: Optional[str] = None
    tags: Optional[List[str]] = None

@router.get("/library/techniques")
def library_list_techniques():
    from engine.library_ops import list_techniques
    return list_techniques()

@router.post("/library/techniques")
def library_create_technique(body: LibraryTechniqueBody):
    from engine.library_ops import create_technique
    from engine.studio.world_authoring import mark_library_dirty_for_used_by

    try:
        out = create_technique(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    mark_library_dirty_for_used_by(GAME_SESSION, out.get("used_by") or [])
    return out

@router.patch("/library/techniques/{technique_id}")
def library_update_technique(technique_id: str, body: LibraryTechniquePatchBody):
    from engine.library_ops import get_technique, update_technique
    from engine.studio.world_authoring import mark_library_dirty_for_used_by

    prev = get_technique(technique_id) or {}
    try:
        # exclude_unset so explicit mechanics: null can clear authored combat numbers
        out = update_technique(technique_id, body.model_dump(exclude_unset=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    used = list(set((prev.get("used_by") or []) + (out.get("used_by") or [])))
    mark_library_dirty_for_used_by(GAME_SESSION, used)
    return out

@router.delete("/library/techniques/{technique_id}")
def library_delete_technique(technique_id: str, force: bool = False):
    from engine.library_ops import delete_technique, get_technique
    from engine.studio.world_authoring import mark_library_dirty_for_used_by

    prev = get_technique(technique_id) or {}
    try:
        out = delete_technique(technique_id, force=force)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_library_dirty_for_used_by(GAME_SESSION, prev.get("used_by") or [])
    return out


@router.post("/library/techniques/{technique_id}/icon")
async def library_post_technique_icon(
    technique_id: str,
    file: UploadFile = File(...),
):
    from engine.library_ops import save_technique_icon

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    try:
        url = save_technique_icon(technique_id, data, file.filename or "")
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    ts = int(time.time_ns())
    return {"status": "uploaded", "image": f"{url}?t={ts}"}


@router.get("/library/techniques/{technique_id}/icon")
def library_get_technique_icon(technique_id: str):
    from engine.library_ops import find_technique_icon_path

    p = find_technique_icon_path(technique_id)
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

@router.post("/library/techniques/{technique_id}/link")
def library_link_technique(technique_id: str, body: LibraryLinkBody):
    from engine.library_ops import link_technique
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = link_technique(
            technique_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = (body.world_id or body.char_world or "").strip().lower()
    if wid:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out

@router.post("/library/techniques/{technique_id}/unlink")
def library_unlink_technique(technique_id: str, body: LibraryLinkBody):
    from engine.library_ops import unlink_technique
    from engine.studio.world_authoring import mark_studio_dirty_if_active
    try:
        out = unlink_technique(
            technique_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = (body.world_id or body.char_world or "").strip().lower()
    if wid:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out

@router.post("/library/techniques/import")
def library_import_techniques(body: LibraryBulkImportBody):
    from engine.library_ops import import_techniques_entries
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = import_techniques_entries(body.entries, skip_existing=body.skip_existing)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    sm = (GAME_SESSION.get("context") or {}).get("state_manager")
    if sm is not None and hasattr(sm, "world_name"):
        mark_studio_dirty_if_active(GAME_SESSION, str(sm.world_name))
    return out

class LibraryItemBody(BaseModel):
    id: Optional[str] = None
    name: str
    description: str = ""
    prompt_blurb: str = ""
    tags: List[str] = []
    slot: str = ""
    effects: str = ""
    attributes: Dict[str, Any] = {}
    stackable: bool = True
    default_qty: int = 1
    icon_name: str = ""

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
    icon_name: Optional[str] = None

@router.get("/library/items")
def library_list_items():
    from engine.library_ops import list_items
    return list_items()

@router.post("/library/items")
def library_create_item(body: LibraryItemBody):
    from engine.library_ops import create_item
    from engine.studio.world_authoring import mark_library_dirty_for_used_by

    try:
        out = create_item(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    mark_library_dirty_for_used_by(GAME_SESSION, out.get("used_by") or [])
    return out

@router.patch("/library/items/{item_id}")
def library_update_item(item_id: str, body: LibraryItemPatchBody):
    from engine.library_ops import get_item, update_item
    from engine.studio.world_authoring import mark_library_dirty_for_used_by

    prev = get_item(item_id) or {}
    try:
        out = update_item(item_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    used = list(set((prev.get("used_by") or []) + (out.get("used_by") or [])))
    mark_library_dirty_for_used_by(GAME_SESSION, used)
    return out

@router.delete("/library/items/{item_id}")
def library_delete_item(item_id: str, force: bool = False):
    from engine.library_ops import delete_item, get_item
    from engine.studio.world_authoring import mark_library_dirty_for_used_by

    prev = get_item(item_id) or {}
    try:
        out = delete_item(item_id, force=force)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    mark_library_dirty_for_used_by(GAME_SESSION, prev.get("used_by") or [])
    return out

@router.post("/library/items/{item_id}/link")
def library_link_item(item_id: str, body: LibraryLinkBody):
    from engine.library_ops import link_item
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = link_item(
            item_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = (body.world_id or body.char_world or "").strip().lower()
    if wid:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out

@router.post("/library/items/{item_id}/unlink")
def library_unlink_item(item_id: str, body: LibraryLinkBody):
    from engine.library_ops import unlink_item
    from engine.studio.world_authoring import mark_studio_dirty_if_active
    try:
        out = unlink_item(
            item_id,
            world_id=(body.world_id or "").strip().lower() or None,
            char_id=(body.char_id or "").strip() or None,
            char_world=(body.char_world or "").strip().lower() or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = (body.world_id or body.char_world or "").strip().lower()
    if wid:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out

@router.post("/library/items/import")
def library_import_items(body: LibraryBulkImportBody):
    from engine.library_ops import import_items_entries
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = import_items_entries(body.entries, skip_existing=body.skip_existing)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    sm = (GAME_SESSION.get("context") or {}).get("state_manager")
    if sm is not None and hasattr(sm, "world_name"):
        mark_studio_dirty_if_active(GAME_SESSION, str(sm.world_name))
    return out

@router.post("/library/items/{item_id}/icon")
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

@router.get("/library/items/{item_id}/icon")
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


@router.post("/library/status/{status_id}/icon")
async def library_post_status_icon(
    status_id: str,
    file: UploadFile = File(...),
):
    from engine.library_ops import save_status_icon

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    try:
        url = save_status_icon(status_id, data, file.filename or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    ts = int(time.time_ns())
    return {"status": "uploaded", "image": f"{url}?t={ts}"}


@router.get("/library/status/{status_id}/icon")
def library_get_status_icon(status_id: str):
    from engine.library_ops import find_status_icon_path

    p = find_status_icon_path(status_id)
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


class LibraryStatusBody(BaseModel):
    id: Optional[str] = None
    name: str
    description: str = ""
    tags: List[str] = []
    icon_name: str = ""
    mechanics: Optional[dict] = None


class LibraryStatusPatchBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    icon_name: Optional[str] = None
    mechanics: Optional[dict] = None


@router.get("/library/status")
def library_list_status():
    from engine.library_ops import list_status_effects

    return list_status_effects()


@router.post("/library/status/import")
def library_import_status(body: LibraryBulkImportBody):
    from engine.library_ops import import_status_entries
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    try:
        out = import_status_entries(body.entries, skip_existing=body.skip_existing)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    sm = (GAME_SESSION.get("context") or {}).get("state_manager")
    if sm is not None and hasattr(sm, "world_name"):
        mark_studio_dirty_if_active(GAME_SESSION, str(sm.world_name))
    return out


@router.post("/library/status")
def library_create_status(body: LibraryStatusBody):
    from engine.library_ops import create_status_effect

    try:
        return create_status_effect(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch("/library/status/{status_id}")
def library_update_status(status_id: str, body: LibraryStatusPatchBody):
    from engine.library_ops import update_status_effect

    try:
        return update_status_effect(status_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.delete("/library/status/{status_id}")
def library_delete_status(status_id: str):
    from engine.library_ops import delete_status_effect

    try:
        return delete_status_effect(status_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


class LibraryBarBody(BaseModel):
    id: Optional[str] = None
    name: str
    description: str = ""
    tags: List[str] = []
    color: str = ""
    icon_name: str = ""
    minimum: int = 0
    maximum: int = 100
    start: int = 0
    bands: List[dict] = []


class LibraryBarPatchBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    color: Optional[str] = None
    icon_name: Optional[str] = None
    minimum: Optional[int] = None
    maximum: Optional[int] = None
    start: Optional[int] = None
    bands: Optional[List[dict]] = None


def _mark_live_world_studio_dirty() -> None:
    """Refresh the active session after a global library write (bars have no world id)."""
    from engine.studio.world_authoring import mark_studio_dirty_if_active

    ctx = GAME_SESSION.get("context")
    sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
    wid = str(getattr(sm, "world_name", "") or "").strip().lower()
    if wid:
        mark_studio_dirty_if_active(GAME_SESSION, wid)


@router.get("/library/bars")
def library_list_bars():
    from engine.library.bars import list_bars

    return list_bars()


@router.post("/library/bars")
def library_create_bar(body: LibraryBarBody):
    from engine.library.bars import create_bar

    try:
        out = create_bar(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _mark_live_world_studio_dirty()
    return out


@router.patch("/library/bars/{bar_id}")
def library_update_bar(bar_id: str, body: LibraryBarPatchBody):
    from engine.library.bars import update_bar

    try:
        out = update_bar(bar_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    _mark_live_world_studio_dirty()
    return out


@router.delete("/library/bars/{bar_id}")
def library_delete_bar(bar_id: str):
    from engine.library.bars import delete_bar

    try:
        out = delete_bar(bar_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    _mark_live_world_studio_dirty()
    return out


@router.get("/library/tracks")
def library_list_tracks():
    from engine.library_ops import list_tracks
    return list_tracks()

@router.post("/library/tracks")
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

@router.patch("/library/tracks/{track_id}")
def library_update_track(track_id: str, body: LibraryTrackPatchBody):
    from engine.library_ops import update_track
    try:
        return update_track(track_id, body.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.delete("/library/tracks/{track_id}")
def library_delete_track(track_id: str, force: bool = False):
    from engine.library_ops import delete_track
    try:
        return delete_track(track_id, force=force)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

@router.post("/library/tracks/{track_id}/link")
def library_link_track(track_id: str, body: LibraryLinkBody):
    from engine.library_ops import link_track
    try:
        return link_track(track_id, world_id=(body.world_id or "").strip().lower() or None)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

@router.post("/library/tracks/{track_id}/unlink")
def library_unlink_track(track_id: str, body: LibraryLinkBody):
    from engine.library_ops import unlink_track
    from engine.studio.world_authoring import mark_studio_dirty_if_active
    try:
        out = unlink_track(track_id, world_id=(body.world_id or "").strip().lower() or None)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    wid = (body.world_id or "").strip().lower()
    if wid:
        mark_studio_dirty_if_active(GAME_SESSION, wid)
    return out

@router.post("/library/tracks/import")
def library_import_tracks(body: LibraryBulkImportBody):
    from engine.library_ops import import_tracks_metadata

    try:
        return import_tracks_metadata(body.entries, skip_existing=body.skip_existing)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

