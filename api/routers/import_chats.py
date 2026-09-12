from __future__ import annotations

import json
from typing import Any, Optional, Union

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from engine.chat_import import (
    FORMAT_CAI_TOOLS,
    FORMAT_ET_SESSION,
    FORMAT_ST_CARD_JSON,
    FORMAT_ST_CARD_PNG,
    FORMAT_ST_JSONL,
    ChatImportError,
    import_chats_to_sessions,
    parse_chat_upload,
    sniff_import_bytes,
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
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload.")
    filename = file.filename or ""
    kind = sniff_import_bytes(raw, filename)
    if kind in {FORMAT_ST_CARD_PNG, FORMAT_ST_CARD_JSON}:
        from api.routers.import_cards import _form_bool as _card_bool, _import_resolve_world_id
        from engine.card_parser import CardParseError
        from engine.studio.studio_character_import import import_sillytavern_card_bytes

        wid = _import_resolve_world_id(world_id)
        try:
            out = import_sillytavern_card_bytes(
                raw,
                wid,
                char_id=(char_id or "").strip().lower() or None,
                overwrite=_card_bool(overwrite) if overwrite is not None else _form_bool(overwrite),
            )
        except CardParseError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex
        return {
            "kind": "card",
            "format": kind,
            "status": "imported",
            "success": True,
            "world_id": out["world_id"],
            "char_id": out["char_id"],
            "name": out["name"],
            "review_required": out.get("review_required", False),
            "warnings": out.get("warnings") or [],
        }
    if kind in {FORMAT_ST_JSONL, FORMAT_CAI_TOOLS}:
        try:
            parsed = parse_chat_upload(raw, filename)
            out = import_chats_to_sessions(
                parsed,
                bind_char_id=str(char_id or "").strip(),
                bind_world_id=str(world_id or "standalone").strip() or "standalone",
            )
        except ChatImportError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex
        return {"status": "imported", "success": True, **out}
    if kind == FORMAT_ET_SESSION:
        try:
            text = raw.decode("utf-8-sig")
            session_data = json.loads(text)
        except Exception as ex:
            raise HTTPException(status_code=400, detail="Invalid ElephantTavern session JSON.") from ex
        from engine.context import import_session

        sid = import_session(session_data)
        return {
            "kind": "session",
            "format": FORMAT_ET_SESSION,
            "status": "imported",
            "success": True,
            "session_id": sid,
            "warnings": [],
        }
    raise HTTPException(
        status_code=400,
        detail=(
            "Unrecognized file. Drop a SillyTavern PNG/JSON card, a chat JSONL, "
            "a CAI Tools JSON export, or an ElephantTavern session JSON."
        ),
    )


@router.post("/import/chat/{session_id}/memory-scan")
async def start_chat_memory_scan(session_id: str):
    """Opt-in sandbox-only analyst over an imported Character DM chat."""
    from engine.import_memory_scan import ImportMemoryScanError, start_import_memory_scan

    try:
        return start_import_memory_scan(session_id)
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
