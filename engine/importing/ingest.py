"""Sniff-and-dispatch for dropped files (cards, chats, ElephantTavern sessions).

Studio card preview UX and world ``.etw`` archives stay on their own routes.
Generic ZIP is never a product ingest path. Character.AI GDPR ZIP and Backyard
``.byaf`` are the only named-archive exceptions.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from engine.chat_import import (
    CHAT_SESSION_FORMATS,
    FORMAT_ET_SESSION,
    FORMAT_ST_CARD_JSON,
    FORMAT_ST_CARD_PNG,
    FORMAT_UNKNOWN,
    ChatImportError,
    import_chats_to_sessions,
    parse_chat_upload,
    sniff_import_bytes,
)


class IngestError(ValueError):
    """User-facing ingest failure."""


def resolve_ingest_world_id(world_id: Optional[str] = None) -> str:
    w = str(world_id or "standalone").strip().lower() or "standalone"
    if w == "standalone":
        from engine.studio.world_authoring import ensure_standalone_world

        ensure_standalone_world()
        return w
    from engine.studio.world_authoring import world_exists

    if not world_exists(w):
        from engine.card_ingestor import _ensure_world_scaffold

        _ensure_world_scaffold(w)
    return w


def dispatch_import_bytes(
    raw: bytes,
    filename: str = "",
    *,
    world_id: str = "",
    char_id: str = "",
    overwrite_card: bool = False,
    overwrite_session: bool = False,
) -> Dict[str, Any]:
    """Sniff bytes and import. Never assigns GAME_SESSION."""
    blob = raw or b""
    if not blob:
        raise IngestError("Empty upload.")
    kind = sniff_import_bytes(blob, filename)
    if kind in {FORMAT_ST_CARD_PNG, FORMAT_ST_CARD_JSON}:
        from engine.card_parser import CardParseError
        from engine.studio.studio_character_import import import_sillytavern_card_bytes

        try:
            wid = resolve_ingest_world_id(world_id)
        except ValueError as ex:
            raise IngestError(str(ex)) from ex
        try:
            out = import_sillytavern_card_bytes(
                blob,
                wid,
                char_id=str(char_id or "").strip().lower() or None,
                overwrite=bool(overwrite_card),
            )
        except CardParseError as ex:
            raise IngestError(str(ex)) from ex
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
    if kind in CHAT_SESSION_FORMATS:
        try:
            parsed = parse_chat_upload(blob, filename)
            out = import_chats_to_sessions(
                parsed,
                bind_char_id=str(char_id or "").strip(),
                bind_world_id=str(world_id or "standalone").strip() or "standalone",
            )
        except ChatImportError as ex:
            raise IngestError(str(ex)) from ex
        return {"status": "imported", "success": True, **out}
    if kind == FORMAT_ET_SESSION:
        try:
            text = blob.decode("utf-8-sig")
            session_data = json.loads(text)
        except Exception as ex:
            raise IngestError("Invalid ElephantTavern session JSON.") from ex
        if not isinstance(session_data, dict):
            raise IngestError("Invalid ElephantTavern session JSON.")
        from engine.context import import_session

        result = import_session(session_data, overwrite=bool(overwrite_session))
        sid = result["session_id"] if isinstance(result, dict) else result
        return {
            "kind": "session",
            "format": FORMAT_ET_SESSION,
            "status": "imported",
            "success": True,
            "session_id": sid,
            "memory_imported": bool((result or {}).get("memory_imported")) if isinstance(result, dict) else False,
            "warnings": [],
        }
    if kind == FORMAT_UNKNOWN:
        raise IngestError(
            "Unrecognized file. Drop a character PNG/JSON card, a chat export "
            "(SillyTavern/Chub JSONL, CAI Tools, Janitor JSON, Backyard ChatItems, "
            "OpenAI/ChatGPT/ShareGPT JSON, a Name: transcript, a Character.AI GDPR ZIP, "
            "or a Backyard .byaf), or an ElephantTavern session JSON. Generic ZIP is not imported."
        )
    raise IngestError(
        "Unrecognized file. Drop a character PNG/JSON card, a chat export "
        "(SillyTavern/Chub JSONL, CAI Tools, Janitor JSON, Backyard ChatItems, "
        "OpenAI/ChatGPT/ShareGPT JSON, a Name: transcript, a Character.AI GDPR ZIP, "
        "or a Backyard .byaf), or an ElephantTavern session JSON. Generic ZIP is not imported."
    )
