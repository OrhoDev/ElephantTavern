from __future__ import annotations

import re

from fastapi import HTTPException

from engine import authoring as world_authoring

_SAFE_CHAR_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_\-. ]{0,127}$")
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB for portraits/covers


def validate_world_slug(slug: str) -> str:
    """Normalize and return a safe world slug, or raise 400.

    The pattern lives in ``engine.authoring`` so the HTTP layer and the storage layer
    cannot drift into accepting different ids.
    """
    s = (slug or "").strip().lower()
    if not world_authoring.is_valid_world_slug(s):
        raise HTTPException(status_code=400, detail=f"Invalid world id: '{slug}'")
    return s


def default_world_slug() -> str:
    """First playable world on disk (prefer standalone)."""
    worlds = world_authoring.list_world_ids()
    if "standalone" in worlds:
        return "standalone"
    return worlds[0] if worlds else "standalone"


def validate_char_id(cid: str) -> str:
    """Validate and return a safe char_id, or raise 400."""
    s = (cid or "").strip()
    if not s or not _SAFE_CHAR_ID_RE.fullmatch(s):
        raise HTTPException(status_code=400, detail=f"Invalid character id: '{cid}'")
    return s
