"""Backups of the player's data. Only from the computer the app runs on."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from api.localhost_guard import require_localhost
from engine import backups

router = APIRouter(tags=["backups"])


def _payload(**extra) -> dict:
    return {**backups.status(), "folder": str(backups.backups_dir()), **extra}


@router.get("/backups")
def get_backups(request: Request, size: bool = False):
    require_localhost(request)
    return _payload(**({"bytes": backups.disk_use()} if size else {}))


@router.post("/backups")
def post_backup(request: Request):
    """Back up now."""
    require_localhost(request)
    try:
        row = backups.make_backup("manual")
    except backups.BackupError as exc:
        return JSONResponse({"error": str(exc), "reason": exc.reason}, status_code=409)
    return _payload(made=row, bytes=backups.disk_use())


@router.post("/backups/settings")
def post_backup_settings(request: Request, payload: Optional[dict] = Body(None)):
    require_localhost(request)
    backups.set_enabled(bool((payload or {}).get("enabled")))
    return _payload()


@router.post("/backups/dismiss")
def post_backup_dismiss(request: Request):
    require_localhost(request)
    backups.dismiss()
    return _payload()


@router.post("/backups/restore")
def post_restore(request: Request, payload: Optional[dict] = Body(None)):
    """Ask for a restore at the next start, or take that back with ``cancel``."""
    require_localhost(request)
    body = payload or {}
    if body.get("cancel"):
        backups.cancel_restore()
        return _payload()
    try:
        backups.ask_for_restore(str(body.get("id") or ""), str(body.get("what") or "stories"))
    except KeyError:
        return JSONResponse({"error": "That backup is not there any more."}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return _payload()


@router.delete("/backups/{backup_id}")
def delete_backup(backup_id: str, request: Request):
    require_localhost(request)
    try:
        backups.delete_backup(backup_id)
    except KeyError:
        return JSONResponse({"error": "That backup is not there any more."}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return _payload(bytes=backups.disk_use())
