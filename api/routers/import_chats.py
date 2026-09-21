from __future__ import annotations

from typing import Any, Optional, Union

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from engine.chat_import import (
    ChatImportError,
    import_chats_to_sessions,
    parse_chat_upload,
)

router = APIRouter(tags=["import"])


def _form_bool(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


@router.post("/import/chat")
async def import_chat_file(
    file: UploadFile = File(...),
    char_id: Optional[str] = Form(None),
    world_id: Optional[str] = Form(None),
):
    """Import SillyTavern JSONL or CAI Tools JSON into Character DM sessions."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload.")
    try:
        parsed = parse_chat_upload(raw, file.filename or "")
        out = import_chats_to_sessions(
            parsed,
            bind_char_id=str(char_id or "").strip(),
            bind_world_id=str(world_id or "standalone").strip() or "standalone",
        )
    except ChatImportError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    except Exception as ex:
        raise HTTPException(status_code=400, detail=f"Chat import failed: {ex}") from ex
    return {"status": "imported", "success": True, **out}


@router.post("/import/chat/preview")
async def preview_chat_file(file: UploadFile = File(...)):
    """Parse ST JSONL / CAI Tools JSON without writing sessions."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload.")
    try:
        parsed = parse_chat_upload(raw, file.filename or "")
    except ChatImportError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    chats = []
    for chat in parsed.get("chats") or []:
        if not isinstance(chat, dict):
            continue
        chats.append(
            {
                "character_name": chat.get("character_name"),
                "user_name": chat.get("user_name"),
                "title": chat.get("title"),
                "message_count": len(chat.get("messages") or []),
                "stub_recommended": bool(parsed.get("stub_recommended")),
            }
        )
    return {
        "format": parsed.get("format"),
        "chats": chats,
        "warnings": parsed.get("warnings") or [],
        "stub_recommended": bool(parsed.get("stub_recommended")),
    }


@router.post("/import/ingest")
async def ingest_dropped_file(
    file: UploadFile = File(...),
    world_id: Optional[str] = Form(None),
    char_id: Optional[str] = Form(None),
    overwrite: Union[bool, str] = Form(False),
):
    """
    Sniff a dropped file and import it.

    PNG/JSON cards, SillyTavern JSONL, CAI Tools JSON, or an ElephantTavern session export.
    """
    raw = await file.read()
    from engine.ingest import IngestError, dispatch_import_bytes

    try:
        return dispatch_import_bytes(
            raw,
            file.filename or "",
            world_id=str(world_id or "").strip(),
            char_id=str(char_id or "").strip(),
            overwrite_card=_form_bool(overwrite),
            overwrite_session=_form_bool(overwrite),
        )
    except IngestError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    except ChatImportError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    except Exception as ex:
        raise HTTPException(status_code=400, detail=f"Import failed: {ex}") from ex


@router.post("/import/chat/{session_id}/memory-scan")
async def start_chat_memory_scan(session_id: str):
    """Opt-in sandbox-only analyst over an imported Character DM chat."""
    from api.state import GAME_SESSION
    from engine.import_memory_scan import ImportMemoryScanError, start_import_memory_scan

    try:
        return start_import_memory_scan(session_id, live_session_fn=lambda: GAME_SESSION)
    except ImportMemoryScanError as ex:
        detail = str(ex)
        code = 404 if "not found" in detail.lower() else 400
        raise HTTPException(status_code=code, detail=detail) from ex


@router.get("/import/chat/{session_id}/memory-scan")
async def get_chat_memory_scan(session_id: str):
    from engine.import_memory_scan import get_import_memory_scan

    job = get_import_memory_scan(session_id)
    if not job:
        raise HTTPException(status_code=404, detail="No memory scan for that session.")
    return job
