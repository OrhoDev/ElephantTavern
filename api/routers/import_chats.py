from __future__ import annotations

from typing import Any, Optional, Union

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from api.localhost_guard import require_localhost
from engine.chat_import import (
    ChatImportError,
    import_chats_to_sessions,
    parse_chat_upload,
    preview_chat_upload,
)
from engine.importing.chat_archives import MAX_UNCOMPRESSED_TOTAL

router = APIRouter(tags=["import"])


def _parse_selected_indices(raw: Any) -> Optional[list]:
    if raw is None:
        return None
    if isinstance(raw, list):
        out = []
        for item in raw:
            try:
                out.append(int(item))
            except (TypeError, ValueError):
                continue
        return out
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("["):
        import json

        try:
            data = json.loads(text)
        except json.JSONDecodeError as ex:
            raise HTTPException(status_code=400, detail="selected_indices must be a JSON list of numbers.") from ex
        return _parse_selected_indices(data)
    out = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError as ex:
            raise HTTPException(status_code=400, detail="selected_indices must be integers.") from ex
    return out


from api.form_parsing import parse_form_bool as _form_bool

# Chat archives are larger than the 10 MB portrait cap. The body limit matches the
# uncompressed budget already enforced inside the archive, and reading stops there
# instead of buffering an unbounded stream.
_CHAT_UPLOAD_MAX_BYTES = MAX_UNCOMPRESSED_TOTAL
_UPLOAD_READ_CHUNK = 1024 * 1024


async def _read_capped_upload(file: UploadFile, limit: int) -> bytes:
    """Read an upload, stopping once the body exceeds ``limit``."""
    declared = getattr(file, "size", None)
    try:
        declared_n = int(declared) if declared is not None else None
    except (TypeError, ValueError):
        declared_n = None
    if declared_n is not None and declared_n > limit:
        raise HTTPException(
            status_code=413,
            detail=f"Upload too large (max {limit // (1024 * 1024)} MB).",
        )
    parts: list[bytes] = []
    total = 0
    while True:
        block = await file.read(_UPLOAD_READ_CHUNK)
        if not block:
            break
        total += len(block)
        if total > limit:
            raise HTTPException(
                status_code=413,
                detail=f"Upload too large (max {limit // (1024 * 1024)} MB).",
            )
        parts.append(block)
    return b"".join(parts)


@router.post("/import/chat")
async def import_chat_file(
    file: UploadFile = File(...),
    char_id: Optional[str] = Form(None),
    world_id: Optional[str] = Form(None),
    selected_indices: Optional[str] = Form(None),
):
    """Import a dropped chat file into Character DM sessions."""
    raw = await _read_capped_upload(file, _CHAT_UPLOAD_MAX_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload.")
    try:
        parsed = parse_chat_upload(
            raw,
            file.filename or "",
            selected_indices=_parse_selected_indices(selected_indices),
        )
        out = import_chats_to_sessions(
            parsed,
            bind_char_id=str(char_id or "").strip(),
            bind_world_id=str(world_id or "standalone").strip() or "standalone",
        )
        from api.state import GAME_SESSION
        from engine.import_memory_scan import ImportMemoryScanError, start_import_memory_scan

        scans = []
        for row in out.get("sessions") or []:
            if not isinstance(row, dict):
                continue
            sid = str(row.get("session_id") or "").strip()
            if not sid:
                continue
            try:
                scans.append(start_import_memory_scan(sid, live_session_fn=lambda: GAME_SESSION))
            except ImportMemoryScanError as ex:
                scans.append({"session_id": sid, "status": "failed", "error": str(ex)})
        out["memory_scans"] = scans
    except ChatImportError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    except Exception as ex:
        raise HTTPException(status_code=400, detail=f"Chat import failed: {ex}") from ex
    return {"status": "imported", "success": True, **out}


@router.post("/import/chat/preview")
async def preview_chat_file(file: UploadFile = File(...)):
    """List chat metadata without writing sessions. Archives skip full message bodies."""
    raw = await _read_capped_upload(file, _CHAT_UPLOAD_MAX_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload.")
    try:
        parsed = preview_chat_upload(raw, file.filename or "")
    except ChatImportError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    chats = []
    for chat in parsed.get("chats") or []:
        if not isinstance(chat, dict):
            continue
        chats.append(
            {
                "index": chat.get("index"),
                "character_name": chat.get("character_name"),
                "user_name": chat.get("user_name"),
                "title": chat.get("title"),
                "message_count": chat.get("message_count") or len(chat.get("messages") or []),
                "stub_recommended": bool(parsed.get("stub_recommended")),
            }
        )
    return {
        "format": parsed.get("format"),
        "chats": chats,
        "warnings": parsed.get("warnings") or [],
        "stub_recommended": bool(parsed.get("stub_recommended")),
        "archive": bool(parsed.get("archive")),
        "archive_chat_count": parsed.get("archive_chat_count") or len(chats),
        "needs_selection": bool(parsed.get("needs_selection")),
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

    PNG/JSON cards, chat JSON (SillyTavern/Chub, CAI Tools, Janitor, Backyard ChatItems,
    OpenAI/ChatGPT/ShareGPT), Character.AI GDPR ZIP, Backyard .byaf, plain Name:
    transcripts, or an ElephantTavern session export.     Generic ZIP is rejected.
    """
    raw = await _read_capped_upload(file, _CHAT_UPLOAD_MAX_BYTES)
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


@router.post("/import/obsidian-scan")
def obsidian_vault_scan(payload: dict, request: Request):
    """Host-only dry-run of an Obsidian vault folder. Never writes."""
    require_localhost(request)
    from engine.importing.obsidian_vault import ObsidianVaultError, scan_obsidian_vault

    try:
        return scan_obsidian_vault(str((payload or {}).get("path") or ""))
    except ObsidianVaultError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex


@router.post("/import/obsidian-import")
def obsidian_vault_import(payload: dict, request: Request):
    """Host-only import of markdown notes into a world's lorebook."""
    require_localhost(request)
    from engine.importing.obsidian_vault import ObsidianVaultError, import_obsidian_vault

    body = payload or {}
    try:
        return import_obsidian_vault(
            str(body.get("path") or ""),
            world_id=str(body.get("world_id") or "standalone"),
        )
    except ObsidianVaultError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex


@router.post("/import/st-scan")
def st_folder_scan(payload: dict, request: Request):
    """Host-only dry-run of a SillyTavern data/<user>/ folder. Never writes."""
    require_localhost(request)
    from engine.st_folder_import import StFolderError, scan_st_folder

    try:
        return scan_st_folder(str((payload or {}).get("path") or ""))
    except StFolderError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex


@router.post("/import/st-import")
def st_folder_import(payload: dict, request: Request):
    """Host-only import from a SillyTavern data folder already on this computer."""
    require_localhost(request)
    from engine.st_folder_import import StFolderError, import_st_folder

    body = payload or {}
    include = body.get("include") if isinstance(body.get("include"), dict) else {}
    try:
        return import_st_folder(
            str(body.get("path") or ""),
            include_cards=include.get("cards", True) is not False,
            include_chats=include.get("chats", True) is not False,
            include_lorebooks=include.get("lorebooks", True) is not False,
            include_personas=include.get("personas", True) is not False,
            collision=str(body.get("collision") or "rename"),
            world_id=str(body.get("world_id") or "standalone"),
        )
    except StFolderError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex


@router.post("/import/st-browse")
def st_folder_browse(request: Request):
    """Open a native folder dialog on the host. Falls back to paste-path if it fails."""
    require_localhost(request)
    from engine.st_folder_import import browse_directory

    try:
        path = browse_directory()
    except Exception as ex:
        raise HTTPException(
            status_code=400,
            detail="Could not open a folder dialog. Paste the path instead.",
        ) from ex
    return {"path": path or ""}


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
