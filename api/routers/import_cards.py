from __future__ import annotations

from typing import Any, Optional, Union

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from api.state import GAME_SESSION

router = APIRouter(tags=["import"])

class ImportTextBody(BaseModel):
    description: str = ""
    world_id: Optional[str] = None

class ImportPlaintextBody(BaseModel):
    text: str = ""
    world_id: Optional[str] = None

def _form_bool(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")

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

@router.post("/import/card")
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

    replace_existing = _form_bool(overwrite)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload - choose a PNG or JSON card file.")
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
        out = import_sillytavern_card_bytes(raw, wid, char_id=cid, overwrite=replace_existing)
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
        "collision_policy": out.get("collision_policy") or "created",
        "empty_et_fields": out.get("empty_et_fields") or [],
        "lore_count": out.get("lore_count") or 0,
        "character": out["character"],
        "warnings": out.get("warnings") or [],
    }

@router.post("/import/text")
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

@router.post("/import/plaintext")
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

@router.post("/import/preview")
async def import_character_preview(
    file: UploadFile = File(...),
    world_id: Optional[str] = Form(None),
):
    """Parse a card file without writing; for UI confirmation before import."""
    from engine.card_ingestor import preview_card
    from engine.card_parser import CardParseError

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload - choose a PNG or JSON card file.")
    try:
        return preview_card(raw, world_id=world_id)
    except CardParseError as e:
        raise HTTPException(status_code=400, detail=str(e))

