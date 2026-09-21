"""
Import SillyTavern chat JSONL and CAI Tools transferable JSON.

Writes Character DM sessions (turn_log + export_session shape). Does not scrape
live C.ai, run regex/WI/scripts, or treat imported prose as simulation truth.
Never assigns GAME_SESSION. GDPR ZIPs are not a product path.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from engine.authoring import slugify
from engine.card_parser import PNG_SIGNATURE

FORMAT_ST_CARD_PNG = "st_card_png"
FORMAT_ST_CARD_JSON = "st_card_json"
FORMAT_ST_JSONL = "st_jsonl"
FORMAT_CAI_TOOLS = "cai_tools"
FORMAT_ET_SESSION = "et_session"
FORMAT_UNKNOWN = "unknown"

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
    if blob.startswith(_ZIP_MAGIC) or name.endswith(".zip"):
        return FORMAT_UNKNOWN
    text = _decode_text(blob)
    if not text.strip():
        return FORMAT_UNKNOWN
    if name.endswith(".jsonl") or _looks_like_st_jsonl(text):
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
    from api.play_runtime import ensure_turn_entry_drafts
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
        created_stub = False
        if match is None:
            match = _create_stub_character(char_name, title=chat.get("character_title") or "", source=fmt)
            created_stub = True
            if stub_recommended or fmt == FORMAT_CAI_TOOLS:
                warnings.append(
                    f"{char_name}: imported as a stub card. Personality is usually missing from "
                    "CAI Tools exports. Drop a SillyTavern PNG or paste a definition in Studio."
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


def parse_chat_upload(raw: bytes, filename: str = "") -> Dict[str, Any]:
    kind = sniff_import_bytes(raw, filename)
    if kind == FORMAT_ST_JSONL:
        return parse_sillytavern_jsonl(raw, filename)
    if kind == FORMAT_CAI_TOOLS:
        return parse_cai_tools_json(raw, filename)
    raise ChatImportError(
        "Not a SillyTavern chat JSONL or a CAI Tools JSON export. "
        "Cards use Import card. ElephantTavern session JSON uses session import."
    )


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

    state = StateManager(world_name=sandbox_id)
    try:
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
        except Exception:
            pass
        try:
            from engine.context.session_lifecycle import seed_episodic_turns_from_turn_log

            seed_episodic_turns_from_turn_log(ctx, turn_log)
        except Exception:
            pass
        return save_session(ctx, label=label, turn_log=turn_log)
    finally:
        close_state_manager(state)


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


def _create_stub_character(name: str, *, title: str = "", source: str = "") -> Dict[str, str]:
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
    card = {
        "name": name,
        "type": "character",
        "appearance": "",
        "background": str(title or "").strip(),
        "personality": "",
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
