"""
Import chat files into Character DM sessions.

Known shapes: SillyTavern / Chub JSONL and CCv2–v3 cards, CAI Tools JSON,
Janitor downloader wrappers, Backyard ChatItems JSON, generic OpenAI/ChatGPT/
ShareGPT/Agnai JSON, Name: transcripts, plus two named archives (CAI GDPR ZIP
and Backyard .byaf).

Writes Character DM sessions (turn_log + export_session shape). Does not scrape
live C.ai, run regex/WI/scripts, or treat imported prose as simulation truth.
Never assigns GAME_SESSION. Generic ZIP is still rejected.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from engine.authoring import slugify
from engine.card_parser import PNG_SIGNATURE

FORMAT_ST_CARD_PNG = "st_card_png"
FORMAT_ST_CARD_JSON = "st_card_json"
FORMAT_ST_JSONL = "st_jsonl"
FORMAT_CAI_TOOLS = "cai_tools"
FORMAT_JANITOR = "janitor"
FORMAT_BACKYARD = "backyard"
FORMAT_CAI_GDPR = "cai_gdpr"
FORMAT_BYAF = "byaf"
FORMAT_GENERIC_CHAT = "generic_chat"
FORMAT_ET_SESSION = "et_session"
FORMAT_UNKNOWN = "unknown"

CHAT_SESSION_FORMATS = frozenset(
    {
        FORMAT_ST_JSONL,
        FORMAT_CAI_TOOLS,
        FORMAT_JANITOR,
        FORMAT_BACKYARD,
        FORMAT_CAI_GDPR,
        FORMAT_BYAF,
        FORMAT_GENERIC_CHAT,
    }
)
_STUB_FORMATS = frozenset(
    {
        FORMAT_CAI_TOOLS,
        FORMAT_JANITOR,
        FORMAT_BACKYARD,
        FORMAT_CAI_GDPR,
        FORMAT_BYAF,
        FORMAT_GENERIC_CHAT,
    }
)

MAX_TURNS_PER_CHAT = 4000
MAX_SESSIONS_PER_ARCHIVE = 40
_ZIP_MAGIC = b"PK\x03\x04"


class ChatImportError(ValueError):
    """User-facing import failure."""


def sniff_import_bytes(raw: bytes, filename: str = "") -> str:
    """Detect card / chat / ElephantTavern session from bytes + name."""
    name = str(filename or "").strip().lower()
    blob = raw or b""
    if blob.startswith(PNG_SIGNATURE) or name.endswith(".png"):
        return FORMAT_ST_CARD_PNG
    if blob.startswith(_ZIP_MAGIC) or name.endswith((".zip", ".byaf")):
        from engine.chat_archives import sniff_named_archive

        named = sniff_named_archive(blob, filename)
        return named or FORMAT_UNKNOWN
    text = _decode_text(blob)
    if not text.strip():
        return FORMAT_UNKNOWN
    if _looks_like_st_jsonl(text):
        return FORMAT_ST_JSONL
    if _looks_like_generic_jsonl(text):
        return FORMAT_GENERIC_CHAT
    if name.endswith(".jsonl"):
        return FORMAT_ST_JSONL
    obj = _try_json_object(text)
    if isinstance(obj, dict) and _looks_like_et_session(obj):
        return FORMAT_ET_SESSION
    if isinstance(obj, dict) and _looks_like_cai_tools(obj):
        return FORMAT_CAI_TOOLS
    if isinstance(obj, dict) and _looks_like_st_card_json(obj):
        return FORMAT_ST_CARD_JSON
    if _json_has_st_messages(obj):
        return FORMAT_ST_JSONL
    if isinstance(obj, dict) and _looks_like_backyard(obj):
        return FORMAT_BACKYARD
    if _looks_like_janitor(obj):
        return FORMAT_JANITOR
    if _looks_like_generic_chat(obj):
        return FORMAT_GENERIC_CHAT
    if name.endswith((".txt", ".md")) and _looks_like_plain_transcript(text):
        return FORMAT_GENERIC_CHAT
    if name.endswith(".json"):
        if isinstance(obj, dict) and (obj.get("name") or obj.get("data")):
            return FORMAT_ST_CARD_JSON
    return FORMAT_UNKNOWN


def parse_sillytavern_jsonl(raw: bytes, filename: str = "") -> Dict[str, Any]:
    """Parse ST chat JSONL (or a JSON array/object that wraps the same messages)."""
    text = _decode_text(raw)
    if not text.strip():
        raise ChatImportError("Empty SillyTavern chat file.")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    meta: Dict[str, Any] = {}
    messages: List[Dict[str, Any]] = []
    parsed_objs: List[Any] = []
    jsonl_ok = True
    for ln in lines:
        try:
            parsed_objs.append(json.loads(ln))
        except json.JSONDecodeError:
            jsonl_ok = False
            break
    if jsonl_ok and parsed_objs:
        for obj in parsed_objs:
            if not isinstance(obj, dict):
                continue
            if _is_st_chat_header(obj) and not messages:
                meta = _st_header_meta(obj)
                continue
            if "mes" in obj or "is_user" in obj:
                messages.append(obj)
                continue
            nested = _extract_st_messages(obj)
            if nested:
                messages.extend(nested)
            elif not meta:
                meta = _st_header_meta(obj)
    else:
        obj = _try_json_object(text)
        if obj is None:
            raise ChatImportError("Not a SillyTavern JSONL or JSON chat export.")
        if isinstance(obj, dict):
            meta = _st_header_meta(obj)
        messages = _extract_st_messages(obj)
    if not messages:
        raise ChatImportError("No chat messages found in that SillyTavern file.")
    char_name = str(meta.get("character_name") or "").strip()
    user_name = str(meta.get("user_name") or "").strip() or "You"
    if not char_name:
        char_name = _infer_character_name(messages, user_name)
    normalized = [_normalize_st_message(m, user_name, char_name) for m in messages]
    normalized = [m for m in normalized if m.get("text")]
    if not normalized:
        raise ChatImportError("SillyTavern chat had no message text.")
    return {
        "format": FORMAT_ST_JSONL,
        "filename": filename,
        "chats": [
            {
                "character_name": char_name or "Imported character",
                "user_name": user_name,
                "title": str(meta.get("chat_name") or "").strip() or char_name or "Imported chat",
                "messages": normalized,
            }
        ],
        "warnings": [],
    }


def parse_cai_tools_json(raw: bytes, filename: str = "") -> Dict[str, Any]:
    """Parse CAI Tools transferable JSON (SillyTavern importCAIChat shape)."""
    text = _decode_text(raw)
    obj = _try_json_object(text)
    if not isinstance(obj, dict):
        raise ChatImportError("Not a CAI Tools JSON export.")
    histories = _cai_tools_histories(obj)
    if not histories:
        raise ChatImportError("No chats found in that CAI Tools JSON.")
    char_fallback = ""
    character = obj.get("character")
    if isinstance(character, dict):
        char_fallback = str(character.get("name") or "").strip()
    if not char_fallback:
        char_fallback = str(obj.get("name") or "").strip()
    chats: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for hist in histories:
        if not isinstance(hist, dict):
            continue
        msgs = hist.get("msgs")
        if not isinstance(msgs, list):
            continue
        user_name = "You"
        char_name = char_fallback
        normalized: List[Dict[str, Any]] = []
        for msg in msgs:
            if not isinstance(msg, dict):
                continue
            src = msg.get("src") if isinstance(msg.get("src"), dict) else {}
            is_human = bool(src.get("is_human"))
            name = str(src.get("name") or "").strip()
            body = str(msg.get("text") or "").strip()
            if not body:
                continue
            if is_human:
                if name and name.lower() not in {"you", "user"}:
                    user_name = name
            elif name:
                char_name = char_name or name
            normalized.append(
                {
                    "is_user": is_human,
                    "name": name or (user_name if is_human else char_name),
                    "text": body,
                }
            )
        if not normalized:
            continue
        if not char_name:
            char_name = _infer_character_name(normalized, user_name)
        title = str(hist.get("name") or hist.get("title") or char_name or "Imported chat").strip()
        chats.append(
            {
                "character_name": char_name or "Imported character",
                "user_name": user_name,
                "title": title or char_name or "Imported chat",
                "messages": normalized,
            }
        )
        if len(chats) >= MAX_SESSIONS_PER_ARCHIVE:
            extra = len(histories) - MAX_SESSIONS_PER_ARCHIVE
            if extra > 0:
                warnings.append(
                    f"Imported the first {MAX_SESSIONS_PER_ARCHIVE} chats and skipped {extra} more."
                )
            break
    if not chats:
        raise ChatImportError("CAI Tools JSON had no message text.")
    return {
        "format": FORMAT_CAI_TOOLS,
        "filename": filename,
        "chats": chats,
        "warnings": warnings,
        "stub_recommended": True,
    }


def messages_to_turn_log(
    messages: Sequence[Dict[str, Any]],
    *,
    character_name: str,
    user_name: str = "You",
    scene: str = "",
) -> List[Dict[str, Any]]:
    """Map imported lines to ElephantTavern turn_log entries."""
    from engine.turn_drafts import ensure_turn_entry_drafts
    from engine.narration_panels import narration_to_panels

    now = datetime.now().isoformat()
    loc = str(scene or "").strip() or "Imported chat"
    char = str(character_name or "Character").strip() or "Character"
    player = str(user_name or "You").strip() or "You"
    roster = [{"name": char}, {"name": player}]

    opening: List[str] = []
    rest: List[Dict[str, Any]] = []
    seen_user = False
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        text = str(msg.get("text") or "").strip()
        if not text:
            continue
        is_user = bool(msg.get("is_user"))
        if not seen_user and not is_user:
            opening.append(text)
            continue
        if is_user:
            seen_user = True
        rest.append({"is_user": is_user, "text": text, "name": str(msg.get("name") or "")})

    turn_log: List[Dict[str, Any]] = []
    if opening:
        panels: List[Dict[str, Any]] = []
        for blob in opening:
            panels.extend(_char_text_to_panels(blob, char, player, roster, narration_to_panels))
        bootstrap = {
            "turn": 0,
            "user_input": None,
            "panels": panels,
            "scene": loc,
            "timestamp": now,
            "bootstrap": True,
            "imported": True,
        }
        ensure_turn_entry_drafts(bootstrap)
        turn_log.append(bootstrap)

    pending_user = ""
    pending_replies: List[str] = []

    def flush(turn_no: int) -> None:
        nonlocal pending_user, pending_replies
        if not pending_user and not pending_replies:
            return
        panels: List[Dict[str, Any]] = []
        if pending_user:
            panels.append({"type": "user_action", "text": pending_user})
        for blob in pending_replies:
            panels.extend(_char_text_to_panels(blob, char, player, roster, narration_to_panels))
        entry = {
            "turn": turn_no,
            "user_input": pending_user or None,
            "panels": panels,
            "scene": loc,
            "timestamp": now,
            "imported": True,
        }
        ensure_turn_entry_drafts(entry)
        turn_log.append(entry)
        pending_user = ""
        pending_replies = []

    turn_no = 1
    for msg in rest:
        if msg["is_user"]:
            if pending_user or pending_replies:
                flush(turn_no)
                turn_no += 1
            pending_user = msg["text"]
        else:
            pending_replies.append(msg["text"])
            if len(turn_log) + 1 >= MAX_TURNS_PER_CHAT:
                break
    flush(turn_no)
    if not turn_log:
        raise ChatImportError("Nothing to convert into a session.")
    return turn_log


def import_chats_to_sessions(
    parsed: Dict[str, Any],
    *,
    bind_char_id: str = "",
    bind_world_id: str = "standalone",
) -> Dict[str, Any]:
    """Create stub/library character + Character DM sessions. Never touches GAME_SESSION."""
    chats = [c for c in (parsed.get("chats") or []) if isinstance(c, dict)]
    if not chats:
        raise ChatImportError("No chats to import.")
    warnings = list(parsed.get("warnings") or [])
    stub_recommended = bool(parsed.get("stub_recommended"))
    fmt = str(parsed.get("format") or "")
    created: List[Dict[str, Any]] = []
    for chat in chats[:MAX_SESSIONS_PER_ARCHIVE]:
        char_name = str(chat.get("character_name") or "Imported character").strip() or "Imported character"
        user_name = str(chat.get("user_name") or "You").strip() or "You"
        title = str(chat.get("title") or char_name).strip() or char_name
        messages = chat.get("messages") or []
        created_stub = False
        match: Optional[Dict[str, str]] = None
        try:
            turn_log = messages_to_turn_log(
                messages,
                character_name=char_name,
                user_name=user_name,
                scene=title,
            )
            match = _resolve_character(
                char_name,
                bind_char_id=bind_char_id,
                bind_world_id=bind_world_id,
            )
            if match is None:
                match = _create_stub_character(
                    char_name,
                    title=chat.get("character_title") or "",
                    source=fmt,
                    personality=str(chat.get("character_persona") or "").strip(),
                )
                created_stub = True
                if stub_recommended or fmt in _STUB_FORMATS:
                    warnings.append(
                        f"{char_name}: imported as a stub card. Personality is usually missing from "
                        "chat exports. Drop a character PNG/JSON or paste a definition in Studio."
                    )
            session_id = _write_character_dm_session(
                source_world_id=match["world_id"],
                char_id=match["char_id"],
                char_name=str(match.get("name") or char_name),
                user_name=user_name,
                label=title,
                turn_log=turn_log,
                imported_from=fmt,
            )
        except Exception:
            if created_stub and match and match.get("char_id"):
                _delete_import_stub(str(match["char_id"]))
            raise
        created.append(
            {
                "session_id": session_id,
                "label": title,
                "char_id": match["char_id"],
                "world_id": match["world_id"],
                "char_name": str(match.get("name") or char_name),
                "turn_count": _max_turn(turn_log),
                "stub": created_stub,
            }
        )
    if not created:
        raise ChatImportError("Import produced no sessions.")
    return {
        "kind": "chat",
        "format": fmt,
        "sessions": created,
        "warnings": _unique_warnings(warnings),
        "stub_recommended": stub_recommended,
    }


def parse_chat_upload(
    raw: bytes,
    filename: str = "",
    selected_indices: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    kind = sniff_import_bytes(raw, filename)
    if kind in {FORMAT_CAI_GDPR, FORMAT_BYAF}:
        from engine.chat_archives import parse_named_archive

        return parse_named_archive(raw, filename, selected_indices=selected_indices)
    if kind == FORMAT_ST_JSONL:
        parsed = parse_sillytavern_jsonl(raw, filename)
    elif kind == FORMAT_CAI_TOOLS:
        parsed = parse_cai_tools_json(raw, filename)
    elif kind == FORMAT_BACKYARD:
        parsed = parse_backyard_chat(raw, filename)
    elif kind == FORMAT_JANITOR:
        parsed = parse_generic_chat(raw, filename)
        parsed["format"] = FORMAT_JANITOR
    elif kind == FORMAT_GENERIC_CHAT:
        parsed = parse_generic_chat(raw, filename)
    else:
        raise ChatImportError(
            "Not a chat export we recognize. Use SillyTavern or Chub JSONL/PNG, "
            "CAI Tools JSON, a Character.AI GDPR ZIP, Janitor JSON, Backyard "
            "ChatItems JSON or .byaf, OpenAI-style {messages: [{role, content}]}, "
            "ChatGPT/ShareGPT JSON, or a Name: line transcript (.txt). "
            "Cards use Import card. ElephantTavern session JSON uses session import. "
            "Generic ZIP files are not imported."
        )
    return _select_parsed_chats(parsed, selected_indices)


def preview_chat_upload(raw: bytes, filename: str = "") -> Dict[str, Any]:
    """Metadata-only preview. Named archives do not expand every message body."""
    kind = sniff_import_bytes(raw, filename)
    if kind in {FORMAT_CAI_GDPR, FORMAT_BYAF}:
        from engine.chat_archives import preview_named_archive

        return preview_named_archive(raw, filename)
    parsed = parse_chat_upload(raw, filename)
    chats: List[Dict[str, Any]] = []
    for i, chat in enumerate(parsed.get("chats") or []):
        if not isinstance(chat, dict):
            continue
        chats.append(
            {
                "index": i,
                "character_name": chat.get("character_name"),
                "user_name": chat.get("user_name"),
                "title": chat.get("title"),
                "message_count": len(chat.get("messages") or []),
                "stub_recommended": bool(parsed.get("stub_recommended")),
            }
        )
    return {
        "format": parsed.get("format"),
        "filename": filename,
        "chats": chats,
        "warnings": parsed.get("warnings") or [],
        "stub_recommended": bool(parsed.get("stub_recommended")),
        "archive": False,
        "archive_chat_count": len(chats),
        "needs_selection": False,
    }


def parse_backyard_chat(raw: bytes, filename: str = "") -> Dict[str, Any]:
    """Parse Backyard ChatItems JSON (input/output pairs)."""
    text = _decode_text(raw)
    obj = _try_json_object(text)
    if not isinstance(obj, dict) or not _looks_like_backyard(obj):
        raise ChatImportError("Not a Backyard ChatItems JSON export.")
    items = obj.get("ChatItems") or obj.get("chatItems") or obj.get("chat_items")
    if not isinstance(items, list):
        raise ChatImportError("Backyard export has no ChatItems.")
    meta = _generic_meta(obj)
    char_name = meta.get("character_name") or _stem_title(filename) or "Imported character"
    user_name = meta.get("user_name") or "You"
    messages: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        inp = str(item.get("input") or "").strip()
        out = str(item.get("output") or "").strip()
        if inp:
            messages.append({"is_user": True, "name": user_name, "text": inp})
        if out:
            messages.append({"is_user": False, "name": char_name, "text": out})
        if len(messages) >= MAX_TURNS_PER_CHAT * 2:
            break
    if len(messages) < 2:
        raise ChatImportError("Backyard ChatItems had no message text.")
    title = meta.get("title") or char_name or _stem_title(filename) or "Imported chat"
    return {
        "format": FORMAT_BACKYARD,
        "filename": filename,
        "chats": [
            {
                "character_name": char_name,
                "user_name": user_name,
                "title": title,
                "messages": messages,
            }
        ],
        "warnings": [],
        "stub_recommended": True,
    }


def parse_generic_chat(raw: bytes, filename: str = "") -> Dict[str, Any]:
    """Parse OpenAI / ChatGPT / ShareGPT / Agnai-ish JSON, JSONL, or Name: transcripts."""
    text = _decode_text(raw)
    if not text.strip():
        raise ChatImportError("Empty chat file.")
    chats: List[Dict[str, Any]] = []
    obj = _try_json_object(text)
    if obj is None and _looks_like_generic_jsonl(text):
        obj = [_try_json_object(ln) for ln in text.splitlines() if ln.strip()]
        obj = [x for x in obj if isinstance(x, dict)]
    if obj is not None:
        chats = _generic_chats_from_obj(obj, filename)
    if not chats and _looks_like_plain_transcript(text):
        one = _parse_plain_transcript(text, filename)
        if one:
            chats.append(one)
    if not chats:
        raise ChatImportError(
            "No chat messages found. Exports we read: SillyTavern/Chub JSONL, CAI Tools JSON, "
            "Janitor JSON, Backyard ChatItems, OpenAI-style messages, ChatGPT mapping, "
            "ShareGPT conversations, or Name: lines."
        )
    if len(chats) > MAX_SESSIONS_PER_ARCHIVE:
        extra = len(chats) - MAX_SESSIONS_PER_ARCHIVE
        chats = chats[:MAX_SESSIONS_PER_ARCHIVE]
        warnings = [f"Imported the first {MAX_SESSIONS_PER_ARCHIVE} chats and skipped {extra} more."]
    else:
        warnings = []
    return {
        "format": FORMAT_GENERIC_CHAT,
        "filename": filename,
        "chats": chats,
        "warnings": warnings,
        "stub_recommended": True,
    }


def _write_character_dm_session(
    *,
    source_world_id: str,
    char_id: str,
    char_name: str,
    user_name: str,
    label: str,
    turn_log: List[Dict[str, Any]],
    imported_from: str,
) -> str:
    from engine.runtime_roster import (
        dedupe_active_chars,
        ensure_runtime_user_character,
        finalize_character_dm_roster,
        inject_runtime_npc_character,
        tag_session_roster,
    )
    from engine.context import create_context, ensure_user_character_label, save_session
    from engine.dm_sandbox import provision_dm_sandbox
    from engine.play_profile import apply_play_profile_to_context, merge_systems
    from engine.state_manager import StateManager, close_state_manager
    from engine.studio.library_manager import find_persona_by_id, get_default_persona_id
    from engine.timeline_ops import rebuild_history_from_turn_log

    sandbox_id = ""
    ctx: Optional[Dict[str, Any]] = None
    session_id = ""
    provision = provision_dm_sandbox(source_world_id, char_id)
    sandbox_id = str(provision["world_id"])
    target_char_id = str(provision["char_key"])
    target_name = str(provision.get("target_name") or char_name).strip() or char_name

    persona_id = str(get_default_persona_id() or "").strip()
    persona_found = find_persona_by_id(persona_id) if persona_id else None
    if persona_found:
        user_id = persona_id
        persona_character = persona_found.get("character") or {}
    else:
        user_id = slugify(user_name) or "you"
        persona_character = {
            "name": user_name,
            "type": "persona",
            "character_id": user_id,
            "char_key": user_id,
        }

    state = None
    try:
        state = StateManager(world_name=sandbox_id)
        target_seed = state.get_character(target_char_id) or state.characters.get(target_char_id)
        active_chars: List[Dict[str, Any]] = []
        if target_seed is not None:
            inject_runtime_npc_character(
                state=state,
                active_chars=active_chars,
                npc_id=target_char_id,
                npc_character=target_seed,
            )
        ensure_runtime_user_character(
            state=state,
            active_chars=active_chars,
            user_character_id=user_id,
            persona_character=persona_character if isinstance(persona_character, dict) else None,
            persona_id=persona_id,
        )
        active_chars = dedupe_active_chars(active_chars)
        active_chars = tag_session_roster(active_chars, user_id, persona_id)
        active_chars = finalize_character_dm_roster(
            active_chars,
            user_character_id=user_id,
            persona_id=persona_id,
            target_char_id=target_char_id,
        )
        systems = merge_systems("adaptive", None, character_dm=True, use_inventory=None)
        ctx = create_context(
            state_manager=state,
            characters=active_chars,
            user_character=user_id,
            scene=label,
            mode="api",
            use_inventory=bool(systems.get("inventory", True)),
            memory_isolated=True,
        )
        ctx["systems"] = systems
        apply_play_profile_to_context(ctx, "adaptive")
        ctx["chat_mode"] = "character_dm"
        ctx["target_character_id"] = target_char_id
        ctx["target_character_name"] = target_name
        ctx["target_world_id"] = source_world_id
        ctx["sandbox_world_id"] = sandbox_id
        ctx["source_world_id"] = source_world_id
        ctx["memory_isolated"] = True
        ctx["world_state"] = ""
        ctx["imported_from"] = imported_from
        if persona_id:
            ctx["persona_id"] = persona_id
        ctx["turn_count"] = _max_turn(turn_log)
        ensure_user_character_label(ctx)
        ctx["history"] = rebuild_history_from_turn_log(turn_log, panels_to_text=_panels_to_text)
        try:
            from engine.memory.policy import enable_event_sourced_mode

            enable_event_sourced_mode(ctx)
        except Exception:
            pass
        try:
            from engine.context.session_persist import seed_session_roster_locations

            seed_session_roster_locations(ctx)
            from engine.player_attitude import seed_player_attitudes

            seed_player_attitudes(ctx)
        except Exception:
            pass
        try:
            from engine.context.session_lifecycle import seed_episodic_turns_from_turn_log

            seed_episodic_turns_from_turn_log(ctx, turn_log)
        except Exception:
            pass
        session_id = save_session(ctx, label=label, turn_log=turn_log)
        return session_id
    except Exception:
        _rollback_unfinished_dm_write(session_id, sandbox_id, ctx)
        raise
    finally:
        if state is not None:
            close_state_manager(state)


def _rollback_unfinished_dm_write(session_id: str, sandbox_id: str, context: Optional[Dict[str, Any]]) -> None:
    """Drop a chat import that did not finish. Earlier chats are left alone."""
    if session_id:
        try:
            from engine.session_store import delete_session

            if delete_session(session_id):
                return
        except Exception:
            pass
    if isinstance(context, dict):
        try:
            from engine.memory_store import delete_session_memory

            delete_session_memory(str(context.get("memory_session_id") or ""), context=context)
        except Exception:
            pass
    if sandbox_id:
        try:
            from engine.dm_sandbox import delete_dm_sandbox

            delete_dm_sandbox(sandbox_id)
        except Exception:
            pass


def _delete_import_stub(char_id: str) -> None:
    from engine.character_storage import delete_library_character

    try:
        delete_library_character(char_id)
    except Exception:
        pass


def _resolve_character(
    name: str,
    *,
    bind_char_id: str = "",
    bind_world_id: str = "standalone",
) -> Optional[Dict[str, str]]:
    from engine.studio.library_manager import load_character
    from engine import character_storage as cs

    cid = str(bind_char_id or "").strip().lower()
    wid = str(bind_world_id or "standalone").strip().lower() or "standalone"
    if cid:
        card = load_character(wid, cid) or load_character("standalone", cid)
        if isinstance(card, dict):
            return {
                "world_id": wid if load_character(wid, cid) else "standalone",
                "char_id": cid,
                "name": str(card.get("name") or name),
            }
    needle = str(name or "").strip().lower()
    if not needle:
        return None
    for char_key in cs.list_library_character_ids():
        card = cs.load_library_character(char_key)
        if not isinstance(card, dict):
            continue
        if str(card.get("type") or "").strip().lower() == "persona":
            continue
        if str(card.get("name") or "").strip().lower() == needle:
            return {
                "world_id": "standalone",
                "char_id": str(char_key).strip().lower(),
                "name": str(card.get("name") or name),
            }
    return None


def _create_stub_character(
    name: str,
    *,
    title: str = "",
    source: str = "",
    personality: str = "",
) -> Dict[str, str]:
    from engine.studio.library_manager import save_studio_character
    from engine.studio.studio_character_import import allocate_unique_char_key
    from engine.studio.world_authoring import ensure_standalone_world

    ensure_standalone_world()
    char_id = allocate_unique_char_key("standalone", name)
    note = (
        "Stub imported from a chat log. Add a SillyTavern PNG or paste a definition "
        "in Studio if you have the character card."
    )
    if source == FORMAT_CAI_TOOLS:
        note = (
            "Stub from a CAI Tools JSON export. Prompt and personality "
            "are usually missing. Drop a SillyTavern PNG or paste a definition if you have one."
        )
    elif source == FORMAT_CAI_GDPR:
        note = (
            "Stub from a Character.AI GDPR ZIP. Prompt and personality are usually missing. "
            "Drop a SillyTavern PNG or paste a definition if you have one."
        )
    elif source == FORMAT_BYAF:
        note = "Stub from a Backyard .byaf archive. Add a portrait in Studio if you have one."
    elif source == FORMAT_BACKYARD:
        note = "Stub from a Backyard ChatItems JSON export. Add a definition in Studio if you have one."
    elif source == FORMAT_JANITOR:
        note = "Stub from a Janitor chat export. Drop a PNG/JSON card or paste a definition if you have one."
    persona = str(personality or "").strip()
    card = {
        "name": name,
        "type": "character",
        "appearance": "",
        "background": str(title or "").strip(),
        "personality": persona[:8000],
        "speech_style": "",
        "combat_behavior": "",
        "goals": [],
        "imported_from": source or "chat_import",
        "import_notes": note,
        "import_review_recommended": True,
        "state": {
            "form": "base",
            "conditions": [],
            "unlocked_techniques": [],
            "relationships": {},
        },
    }
    save_studio_character("standalone", char_id, card, is_override=False)
    return {"world_id": "standalone", "char_id": char_id, "name": name}


def _char_text_to_panels(
    text: str,
    char_name: str,
    player_name: str,
    roster: List[Dict[str, str]],
    narration_to_panels,
) -> List[Dict[str, Any]]:
    raw = str(text or "").strip()
    if not raw:
        return []
    try:
        panels = narration_to_panels(raw, player_name=player_name, characters=roster)
    except Exception:
        panels = []
    if not panels:
        return [{"type": "dialogue", "speaker": char_name, "text": raw}]
    out: List[Dict[str, Any]] = []
    for panel in panels:
        if not isinstance(panel, dict):
            continue
        p = dict(panel)
        if p.get("type") == "dialogue" and not str(p.get("speaker") or "").strip():
            p["speaker"] = char_name
        out.append(p)
    return out or [{"type": "dialogue", "speaker": char_name, "text": raw}]


def _panels_to_text(panels: Any) -> str:
    bits: List[str] = []
    for panel in panels or []:
        if not isinstance(panel, dict):
            continue
        if str(panel.get("type") or "") == "user_action":
            continue
        text = str(panel.get("text") or "").strip()
        if text:
            bits.append(text)
    return "\n".join(bits)


def _max_turn(turn_log: Sequence[Dict[str, Any]]) -> int:
    n = 0
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        try:
            n = max(n, int(entry.get("turn") or 0))
        except (TypeError, ValueError):
            continue
    return n


def _select_parsed_chats(
    parsed: Dict[str, Any],
    selected_indices: Optional[Sequence[int]],
) -> Dict[str, Any]:
    chats = [c for c in (parsed.get("chats") or []) if isinstance(c, dict)]
    if selected_indices is None:
        parsed["chats"] = chats
        return parsed
    warnings = list(parsed.get("warnings") or [])
    picked: List[Dict[str, Any]] = []
    seen = set()
    for raw_i in selected_indices:
        try:
            i = int(raw_i)
        except (TypeError, ValueError):
            continue
        if i < 0 or i >= len(chats) or i in seen:
            continue
        seen.add(i)
        picked.append(chats[i])
        if len(picked) >= MAX_SESSIONS_PER_ARCHIVE:
            extra = len(list(selected_indices)) - len(picked)
            if extra > 0:
                warnings.append(
                    f"Imported the first {MAX_SESSIONS_PER_ARCHIVE} selected chats."
                )
            break
    if not picked:
        raise ChatImportError("Select at least one chat to import.")
    parsed["chats"] = picked
    parsed["warnings"] = _unique_warnings(warnings)
    return parsed


def _looks_like_backyard(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    items = obj.get("ChatItems") or obj.get("chatItems") or obj.get("chat_items")
    if not isinstance(items, list) or not items:
        return False
    first = next((x for x in items if isinstance(x, dict)), None)
    return isinstance(first, dict) and ("input" in first or "output" in first)


def _looks_like_janitor(obj: Any) -> bool:
    if obj is None:
        return False
    blob = _unwrap_janitor(obj) if isinstance(obj, dict) else obj
    if isinstance(blob, dict):
        if blob is not obj and (blob.get("messages") or blob.get("chat")):
            return True
        msgs = blob.get("messages")
        if isinstance(msgs, list):
            for item in msgs[:12]:
                if isinstance(item, dict) and ("is_bot" in item or item.get("is_name") is True):
                    return True
        if isinstance(obj.get("chat"), (dict, list)):
            return True
    if isinstance(obj, list) and obj and isinstance(obj[0], dict):
        if _looks_like_janitor(obj[0]):
            return True
    return False


def _unwrap_janitor(obj: Any, depth: int = 0) -> Any:
    if not isinstance(obj, dict) or depth > 6:
        return obj
    data = obj.get("data")
    if (
        isinstance(data, dict)
        and not obj.get("messages")
        and not isinstance(obj.get("chat"), (dict, list))
        and (data.get("messages") or data.get("chat"))
    ):
        merged = {k: v for k, v in obj.items() if k != "data"}
        for key, val in data.items():
            if key == "data":
                continue
            if key not in merged or not merged[key]:
                merged[key] = val
        return _unwrap_janitor(merged, depth + 1)
    chat = obj.get("chat")
    if isinstance(chat, list):
        merged = dict(obj)
        merged["messages"] = [x for x in chat if isinstance(x, dict)]
        return merged
    if isinstance(chat, dict):
        merged = dict(obj)
        nested = chat.get("messages")
        if isinstance(nested, list):
            merged["messages"] = [x for x in nested if isinstance(x, dict)]
        for key in ("character_name", "character", "title", "name", "user_name"):
            if not merged.get(key) and chat.get(key):
                merged[key] = chat.get(key)
        return merged
    return obj


def _unique_warnings(items: Iterable[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        s = str(item or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _decode_text(raw: bytes) -> str:
    if not raw:
        return ""
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    for enc in ("utf-8", "utf-8-sig", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _try_json_object(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _looks_like_st_jsonl(text: str) -> bool:
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            return False
        if isinstance(obj, dict) and ("mes" in obj or "is_user" in obj or "chat_metadata" in obj):
            return True
        return False
    return False


def _looks_like_st_card_json(obj: Dict[str, Any]) -> bool:
    if obj.get("spec") in {"chara_card_v2", "chara_card_v3"}:
        return True
    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    if not isinstance(data, dict):
        return False
    if data.get("mes") is not None and data.get("is_user") is not None:
        return False
    return bool(str(data.get("name") or "").strip()) and (
        "description" in data or "personality" in data or "first_mes" in data or "first_message" in data
    )


def _looks_like_et_session(obj: Dict[str, Any]) -> bool:
    info = obj.get("export_info") if isinstance(obj.get("export_info"), dict) else {}
    engine = str(info.get("engine") or "").strip()
    if engine == "ElephantTavern":
        return True
    meta = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
    if meta.get("session_id") and isinstance(obj.get("turn_log"), list) and isinstance(obj.get("context"), dict):
        return True
    return False


def _json_has_st_messages(obj: Any) -> bool:
    return bool(_extract_st_messages(obj))


def _is_st_chat_header(obj: Dict[str, Any]) -> bool:
    if obj.get("chat_metadata") is not None:
        return True
    if "mes" not in obj and ("user_name" in obj or "character_name" in obj):
        return True
    return False


def _st_header_meta(obj: Dict[str, Any]) -> Dict[str, Any]:
    cm = obj.get("chat_metadata") if isinstance(obj.get("chat_metadata"), dict) else {}
    return {
        "user_name": str(obj.get("user_name") or cm.get("user_name") or "").strip(),
        "character_name": str(obj.get("character_name") or cm.get("character_name") or "").strip(),
        "chat_name": str(obj.get("chat_name") or cm.get("note") or "").strip(),
    }


def _extract_st_messages(obj: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict) and ("mes" in item or "is_user" in item):
                out.append(item)
            else:
                out.extend(_extract_st_messages(item))
        return out
    if not isinstance(obj, dict):
        return out
    for key in ("messages", "mes", "chat", "entries"):
        val = obj.get(key)
        if isinstance(val, list):
            out.extend(_extract_st_messages(val))
    if "mes" in obj or "is_user" in obj:
        out.append(obj)
    return out


def _normalize_st_message(obj: Dict[str, Any], user_name: str, char_name: str) -> Dict[str, Any]:
    text = str(obj.get("mes") or obj.get("message") or obj.get("text") or "").strip()
    is_user = obj.get("is_user")
    if is_user is None:
        name = str(obj.get("name") or obj.get("is_name") or "").strip().lower()
        is_user = name in {user_name.lower(), "user", "you"} and name != char_name.lower()
    else:
        is_user = bool(is_user)
    name = str(obj.get("name") or (user_name if is_user else char_name)).strip()
    return {"is_user": is_user, "name": name, "text": text}


def _infer_character_name(messages: Sequence[Dict[str, Any]], user_name: str) -> str:
    user_l = user_name.lower()
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        if msg.get("is_user") is False:
            name = str(msg.get("name") or "").strip()
            if name and name.lower() not in {user_l, "user", "you"}:
                return name
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        name = str(msg.get("name") or "").strip()
        if name and name.lower() not in {user_l, "user", "you"}:
            return name
    return "Imported character"


def _cai_tools_histories(obj: Any) -> List[Any]:
    if not isinstance(obj, dict):
        return []
    h = obj.get("histories")
    if isinstance(h, dict):
        inner = h.get("histories")
        if isinstance(inner, list):
            return inner
        if isinstance(h.get("msgs"), list):
            return [h]
    if isinstance(h, list):
        return h
    return []


def _looks_like_cai_tools(obj: Any) -> bool:
    histories = _cai_tools_histories(obj)
    if not histories:
        return False
    first = next((h for h in histories if isinstance(h, dict)), None)
    if not isinstance(first, dict):
        return False
    msgs = first.get("msgs")
    if not isinstance(msgs, list) or not msgs:
        return False
    m0 = next((m for m in msgs if isinstance(m, dict)), None)
    return isinstance(m0, dict) and ("text" in m0 or "src" in m0)


_USER_ROLES = {"user", "human", "you", "player", "person", "input"}
_ASSISTANT_ROLES = {
    "assistant", "bot", "gpt", "chatgpt", "character", "char", "npc",
    "model", "ai", "charai",
}
_SKIP_ROLES = {"system", "tool", "developer", "function"}
_PLAIN_LINE = re.compile(r"^\s*(?:\*\*)?([^:*\n]{1,48})(?:\*\*)?:\s+(.+)$")


def _looks_like_generic_jsonl(text: str) -> bool:
    n = 0
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            return False
        if not isinstance(obj, dict):
            return False
        if not (_content_to_text(obj) or _generic_role(obj)):
            return False
        n += 1
        if n >= 2:
            return True
    return False


def _looks_like_generic_chat(obj: Any) -> bool:
    if obj is None:
        return False
    if isinstance(obj, dict) and isinstance(obj.get("mapping"), dict):
        return bool(_chatgpt_branch_raw(obj))
    chats = _generic_chats_from_obj(obj, "")
    return any(len(c.get("messages") or []) >= 2 for c in chats)


def _looks_like_plain_transcript(text: str) -> bool:
    names: set[str] = set()
    n = 0
    for ln in text.splitlines():
        m = _PLAIN_LINE.match(ln)
        if not m:
            continue
        names.add(m.group(1).strip().lower())
        n += 1
        if n >= 2 and len(names) >= 2:
            return True
    return False


def _generic_chats_from_obj(obj: Any, filename: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(obj, list):
        if obj and isinstance(obj[0], dict) and _looks_like_chat_container(obj[0]):
            for item in obj[:MAX_SESSIONS_PER_ARCHIVE]:
                chat = _chat_from_generic_blob(item, filename)
                if chat:
                    out.append(chat)
            return out
        chat = _chat_from_generic_blob(obj, filename)
        if chat:
            out.append(chat)
        return out
    if not isinstance(obj, dict):
        return out
    bundled = obj.get("chats")
    if isinstance(bundled, list) and bundled and not _extract_generic_raw(obj):
        for item in bundled[:MAX_SESSIONS_PER_ARCHIVE]:
            chat = _chat_from_generic_blob(item, filename)
            if chat:
                out.append(chat)
        if out:
            return out
    chat = _chat_from_generic_blob(obj, filename)
    if chat:
        out.append(chat)
    return out


def _looks_like_chat_container(obj: Dict[str, Any]) -> bool:
    if isinstance(obj.get("mapping"), dict):
        return True
    if isinstance(obj.get("conversations"), list):
        return True
    if isinstance(obj.get("messages"), list):
        return True
    if isinstance(obj.get("message"), list):
        return True
    if isinstance(obj.get("chat"), (dict, list)):
        return True
    if isinstance(obj.get("ChatItems") or obj.get("chatItems"), list):
        return True
    return False


def _chat_from_generic_blob(blob: Any, filename: str) -> Optional[Dict[str, Any]]:
    if isinstance(blob, dict):
        blob = _unwrap_janitor(blob)
    meta = _generic_meta(blob)
    raw_msgs = _extract_generic_raw(blob)
    user_name = meta.get("user_name") or "You"
    char_name = meta.get("character_name") or ""
    normalized: List[Dict[str, Any]] = []
    for item in raw_msgs:
        row = _normalize_generic_message(item, user_name, char_name)
        if row:
            normalized.append(row)
    if len(normalized) < 2:
        return None
    if not char_name:
        char_name = _infer_character_name(normalized, user_name)
    title = meta.get("title") or char_name or _stem_title(filename)
    return {
        "character_name": char_name or "Imported character",
        "user_name": user_name,
        "title": title or char_name or "Imported chat",
        "messages": normalized,
    }


def _generic_meta(blob: Any) -> Dict[str, str]:
    if isinstance(blob, dict):
        char = blob.get("character")
        char_name = ""
        if isinstance(char, dict):
            char_name = str(char.get("name") or "").strip()
        elif isinstance(char, str):
            char_name = char.strip()
        user = blob.get("user") or blob.get("persona")
        user_name = ""
        if isinstance(user, dict):
            user_name = str(user.get("name") or "").strip()
        elif isinstance(user, str):
            user_name = user.strip()
        return {
            "character_name": str(
                blob.get("character_name") or char_name or blob.get("bot") or ""
            ).strip(),
            "user_name": str(blob.get("user_name") or user_name).strip(),
            "title": str(blob.get("title") or blob.get("chat_name") or blob.get("name") or "").strip(),
        }
    return {"character_name": "", "user_name": "", "title": ""}


def _extract_generic_raw(blob: Any) -> List[Dict[str, Any]]:
    if isinstance(blob, list):
        return [x for x in blob if isinstance(x, dict)]
    if not isinstance(blob, dict):
        return []
    mapped = _chatgpt_branch_raw(blob)
    if mapped:
        return mapped
    for key in ("messages", "message", "chat_messages", "conversations", "entries", "history", "chat"):
        val = blob.get(key)
        if isinstance(val, list) and val and isinstance(val[0], dict):
            return [x for x in val if isinstance(x, dict)]
        if isinstance(val, dict):
            nested = val.get("messages") or val.get("message")
            if isinstance(nested, list):
                return [x for x in nested if isinstance(x, dict)]
    data = blob.get("data")
    if isinstance(data, dict):
        nested = data.get("message") or data.get("messages")
        if isinstance(nested, list):
            return [x for x in nested if isinstance(x, dict)]
    return []


def _chatgpt_branch_raw(obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    mapping = obj.get("mapping")
    if not isinstance(mapping, dict) or not mapping:
        return []
    node_id = obj.get("current_node")
    if not node_id:
        for nid, node in mapping.items():
            if isinstance(node, dict) and not node.get("children"):
                node_id = nid
                break
    chain: List[Dict[str, Any]] = []
    seen: set[str] = set()
    while node_id and node_id not in seen:
        seen.add(str(node_id))
        node = mapping.get(node_id)
        if not isinstance(node, dict):
            break
        msg = node.get("message")
        if isinstance(msg, dict):
            chain.append(msg)
        node_id = node.get("parent")
    chain.reverse()
    return chain


def _generic_role(obj: Dict[str, Any]) -> str:
    if "is_bot" in obj:
        return "assistant" if obj.get("is_bot") else "user"
    if isinstance(obj.get("author"), dict):
        role = str(obj["author"].get("role") or "").strip().lower()
        if role:
            return role
    for key in ("role", "from", "adapter", "type", "sender"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    src = obj.get("src")
    if isinstance(src, dict):
        if "is_human" in src:
            return "user" if src.get("is_human") else "assistant"
        role = str(src.get("role") or "").strip().lower()
        if role:
            return role
    return ""


def _generic_name(obj: Dict[str, Any]) -> str:
    if isinstance(obj.get("author"), dict):
        name = str(obj["author"].get("name") or "").strip()
        if name:
            return name
    src = obj.get("src")
    if isinstance(src, dict):
        name = str(src.get("name") or "").strip()
        if name:
            return name
    for key in ("name", "handle", "speaker", "character"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _content_to_text(value: Any, depth: int = 0) -> str:
    if depth > 5 or value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value).strip()
    if isinstance(value, list):
        parts = [_content_to_text(p, depth + 1) for p in value]
        return "\n".join(p for p in parts if p).strip()
    if isinstance(value, dict):
        if isinstance(value.get("parts"), list):
            t = _content_to_text(value["parts"], depth + 1)
            if t:
                return t
        for key in ("text", "mes", "msg", "value", "say", "data", "content", "message"):
            if key in value:
                t = _content_to_text(value[key], depth + 1)
                if t:
                    return t
    return ""


def _normalize_generic_message(
    obj: Dict[str, Any],
    user_name: str,
    char_name: str,
) -> Optional[Dict[str, Any]]:
    role = _generic_role(obj)
    if role in _SKIP_ROLES:
        return None
    text = _content_to_text(obj)
    if not text:
        return None
    name = _generic_name(obj)
    is_user: Optional[bool] = None
    if "is_user" in obj:
        is_user = bool(obj.get("is_user"))
    elif "is_human" in obj:
        is_user = bool(obj.get("is_human"))
    elif "is_bot" in obj:
        is_user = not bool(obj.get("is_bot"))
    elif role in _USER_ROLES:
        is_user = True
    elif role in _ASSISTANT_ROLES:
        is_user = False
    elif name:
        lower = name.lower()
        if lower in {user_name.lower(), "you", "user"}:
            is_user = True
        elif char_name and lower == char_name.lower():
            is_user = False
        elif lower in {"you"}:
            is_user = True
    if is_user is None:
        is_user = False
    if not name:
        name = user_name if is_user else (char_name or "Character")
    return {"is_user": is_user, "name": name, "text": text}


def _parse_plain_transcript(text: str, filename: str) -> Optional[Dict[str, Any]]:
    messages: List[Dict[str, Any]] = []
    for ln in text.splitlines():
        m = _PLAIN_LINE.match(ln)
        if m:
            messages.append({"name": m.group(1).strip(), "text": m.group(2).strip(), "is_user": False})
            continue
        if messages and ln.strip():
            messages[-1]["text"] = (messages[-1]["text"] + "\n" + ln.strip()).strip()
    if len(messages) < 2:
        return None
    names: List[str] = []
    for msg in messages:
        n = msg["name"]
        if n not in names:
            names.append(n)
    if len(names) < 2:
        return None
    user_name = next((n for n in names if n.lower() in {"you", "user", "player"}), names[0])
    char_name = next((n for n in names if n.lower() != user_name.lower()), names[-1])
    for msg in messages:
        msg["is_user"] = msg["name"].lower() == user_name.lower()
    return {
        "character_name": char_name,
        "user_name": user_name,
        "title": _stem_title(filename) or char_name,
        "messages": messages,
    }


def _stem_title(filename: str) -> str:
    stem = Path(str(filename or "")).stem.replace("_", " ").replace("-", " ").strip()
    return stem
