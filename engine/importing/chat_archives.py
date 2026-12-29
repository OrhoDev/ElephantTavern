"""Named chat archives: CAI GDPR ZIP and Backyard .byaf.

Generic ZIP stays rejected. No live C.ai scrape. Zip-slip and size caps apply.
Preview lists metadata; full message bodies load only for selected chats.
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any, Dict, List, NoReturn, Optional, Sequence, Set, Tuple

FORMAT_CAI_GDPR = "cai_gdpr"
FORMAT_BYAF = "byaf"


def _error(message: str, cause: Optional[BaseException] = None) -> NoReturn:
    from engine.chat_import import ChatImportError

    if cause is not None:
        raise ChatImportError(message) from cause
    raise ChatImportError(message)

MAX_ZIP_MEMBERS = 2000
MAX_UNCOMPRESSED_TOTAL = 80 * 1024 * 1024
MAX_UNCOMPRESSED_FILE = 60 * 1024 * 1024
MAX_ARCHIVE_LIST = 200


def sniff_named_archive(raw: bytes, filename: str = "") -> str:
    """Return cai_gdpr / byaf / empty string (not a named archive)."""
    name = str(filename or "").strip().lower()
    blob = raw or b""
    if not blob.startswith(b"PK\x03\x04") and not name.endswith((".zip", ".byaf")):
        return ""
    try:
        names = _zip_member_names(blob)
    except Exception:
        return ""
    lower = [n.lower() for n in names]
    byafish = name.endswith(".byaf") or any(
        n == "manifest.json" or n.endswith("/manifest.json") for n in lower
    )
    has_scenarios = any("/scenarios/" in n or n.startswith("scenarios/") for n in lower)
    if byafish and (has_scenarios or any("/characters/" in n for n in lower)):
        return FORMAT_BYAF
    has_messages = any(n.endswith("message.json") for n in lower)
    has_meta = any(n.endswith("character.json") or n.endswith("user.json") for n in lower)
    if has_messages and has_meta:
        return FORMAT_CAI_GDPR
    if name.endswith(".byaf"):
        return FORMAT_BYAF
    return ""


def preview_named_archive(raw: bytes, filename: str = "") -> Dict[str, Any]:
    kind = sniff_named_archive(raw, filename)
    if kind == FORMAT_CAI_GDPR:
        return preview_cai_gdpr(raw, filename)
    if kind == FORMAT_BYAF:
        return preview_byaf(raw, filename)
    _error(
        "Not a Character.AI GDPR ZIP or a Backyard .byaf archive. "
        "Generic ZIP files are not imported."
    )


def parse_named_archive(
    raw: bytes,
    filename: str = "",
    *,
    selected_indices: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    kind = sniff_named_archive(raw, filename)
    if kind == FORMAT_CAI_GDPR:
        return parse_cai_gdpr(raw, filename, selected_indices=selected_indices)
    if kind == FORMAT_BYAF:
        return parse_byaf(raw, filename, selected_indices=selected_indices)
    _error(
        "Not a Character.AI GDPR ZIP or a Backyard .byaf archive. "
        "Generic ZIP files are not imported."
    )


def preview_cai_gdpr(raw: bytes, filename: str = "") -> Dict[str, Any]:
    groups, names, user_name, warnings = _gdpr_index(raw)
    chats = []
    for i, group in enumerate(groups[:MAX_ARCHIVE_LIST]):
        chats.append(
            {
                "index": i,
                "character_name": group.get("character_name") or names.get(group.get("character_id") or "") or "Imported character",
                "user_name": user_name,
                "title": group.get("title") or group.get("character_name") or f"Chat {i + 1}",
                "message_count": int(group.get("message_count") or 0),
                "stub_recommended": True,
            }
        )
    if len(groups) > MAX_ARCHIVE_LIST:
        warnings.append(
            f"Archive has {len(groups)} chats; listing the first {MAX_ARCHIVE_LIST}."
        )
    return {
        "format": FORMAT_CAI_GDPR,
        "filename": filename,
        "chats": chats,
        "warnings": warnings,
        "stub_recommended": True,
        "archive": True,
        "archive_chat_count": len(groups),
        "needs_selection": len(groups) > _max_sessions(),
    }


def parse_cai_gdpr(
    raw: bytes,
    filename: str = "",
    *,
    selected_indices: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    groups, names, user_name, warnings = _gdpr_index(raw)
    chosen = _choose_groups(groups, selected_indices, warnings)
    zf = _open_zip(raw)
    message_obj = _read_zip_json(zf, _find_member(zf, "message.json"))
    turns = _gdpr_turn_rows(message_obj)
    by_chat: Dict[str, List[Dict[str, Any]]] = {}
    for row in turns:
        if not isinstance(row, dict):
            continue
        cid = _gdpr_chat_id(row)
        by_chat.setdefault(cid, []).append(row)
    chats: List[Dict[str, Any]] = []
    for group in chosen:
        key = str(group.get("chat_id") or "")
        rows = by_chat.get(key) or []
        char_name = (
            group.get("character_name")
            or names.get(str(group.get("character_id") or ""))
            or "Imported character"
        )
        messages = []
        for row in rows:
            text = _gdpr_text(row)
            if not text:
                continue
            is_user = _gdpr_is_user(row)
            messages.append(
                {
                    "is_user": is_user,
                    "name": user_name if is_user else char_name,
                    "text": text,
                }
            )
        if len(messages) < 2:
            continue
        chats.append(
            {
                "character_name": char_name,
                "user_name": user_name,
                "title": group.get("title") or char_name,
                "messages": messages,
            }
        )
    if not chats:
        _error("No chats with message text in that Character.AI GDPR ZIP.")
    return {
        "format": FORMAT_CAI_GDPR,
        "filename": filename,
        "chats": chats,
        "warnings": warnings,
        "stub_recommended": True,
        "archive": True,
    }


def preview_byaf(raw: bytes, filename: str = "") -> Dict[str, Any]:
    scenarios, char_name, _persona, warnings = _byaf_index(raw)
    chats = []
    for i, sc in enumerate(scenarios[:MAX_ARCHIVE_LIST]):
        chats.append(
            {
                "index": i,
                "character_name": char_name,
                "user_name": "You",
                "title": sc.get("title") or char_name or f"Chat {i + 1}",
                "message_count": int(sc.get("message_count") or 0),
                "stub_recommended": True,
            }
        )
    if len(scenarios) > MAX_ARCHIVE_LIST:
        warnings.append(
            f"Archive has {len(scenarios)} chats; listing the first {MAX_ARCHIVE_LIST}."
        )
    return {
        "format": FORMAT_BYAF,
        "filename": filename,
        "chats": chats,
        "warnings": warnings,
        "stub_recommended": True,
        "archive": True,
        "archive_chat_count": len(scenarios),
        "needs_selection": len(scenarios) > _max_sessions(),
    }


def parse_byaf(
    raw: bytes,
    filename: str = "",
    *,
    selected_indices: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    scenarios, char_name, persona, warnings = _byaf_index(raw)
    chosen = _choose_groups(scenarios, selected_indices, warnings)
    zf = _open_zip(raw)
    chats: List[Dict[str, Any]] = []
    for sc in chosen:
        member = str(sc.get("member") or "")
        obj = _read_zip_json(zf, member)
        if not isinstance(obj, dict):
            continue
        messages = _byaf_messages(obj)
        if len(messages) < 2:
            continue
        chats.append(
            {
                "character_name": char_name,
                "user_name": "You",
                "title": str(obj.get("title") or sc.get("title") or char_name),
                "messages": messages,
                "character_persona": persona,
            }
        )
    if not chats:
        _error("No chats with message text in that Backyard .byaf archive.")
    return {
        "format": FORMAT_BYAF,
        "filename": filename,
        "chats": chats,
        "warnings": warnings,
        "stub_recommended": True,
        "archive": True,
    }


def _max_sessions() -> int:
    from engine.chat_import import MAX_SESSIONS_PER_ARCHIVE

    return int(MAX_SESSIONS_PER_ARCHIVE)


def _choose_groups(
    groups: List[Dict[str, Any]],
    selected_indices: Optional[Sequence[int]],
    warnings: List[str],
) -> List[Dict[str, Any]]:
    from engine.chat_import import MAX_SESSIONS_PER_ARCHIVE

    if selected_indices is None:
        if len(groups) > MAX_SESSIONS_PER_ARCHIVE:
            _error(
                f"This archive has {len(groups)} chats. Select which ones to import "
                f"(up to {MAX_SESSIONS_PER_ARCHIVE})."
            )
        return groups
    picked: List[Dict[str, Any]] = []
    seen: Set[int] = set()
    for raw_i in selected_indices:
        try:
            i = int(raw_i)
        except (TypeError, ValueError):
            continue
        if i < 0 or i >= len(groups) or i in seen:
            continue
        seen.add(i)
        picked.append(groups[i])
        if len(picked) >= MAX_SESSIONS_PER_ARCHIVE:
            extra = len(selected_indices) - len(picked)
            if extra > 0:
                warnings.append(
                    f"Imported the first {MAX_SESSIONS_PER_ARCHIVE} selected chats."
                )
            break
    if not picked:
        _error("Select at least one chat to import.")
    return picked


def _gdpr_index(raw: bytes) -> Tuple[List[Dict[str, Any]], Dict[str, str], str, List[str]]:
    zf = _open_zip(raw)
    warnings: List[str] = []
    char_member = _find_member(zf, "character.json")
    user_member = _find_member(zf, "user.json")
    chat_member = _find_member(zf, "chat.json")
    msg_member = _find_member(zf, "message.json")
    if not msg_member:
        _error("Character.AI GDPR ZIP is missing data/message.json.")
    names = _gdpr_character_names(_read_zip_json(zf, char_member) if char_member else None)
    user_name = _gdpr_user_name(_read_zip_json(zf, user_member) if user_member else None)
    chat_meta = _gdpr_chat_meta(_read_zip_json(zf, chat_member) if chat_member else None)
    turns = _gdpr_turn_rows(_read_zip_json(zf, msg_member))
    order: List[str] = []
    grouped: Dict[str, Dict[str, Any]] = {}
    for row in turns:
        if not isinstance(row, dict):
            continue
        cid = _gdpr_chat_id(row)
        if cid not in grouped:
            order.append(cid)
            extra = chat_meta.get(cid) or {}
            grouped[cid] = {
                "chat_id": cid,
                "character_id": _gdpr_character_id(row) or extra.get("character_id") or "",
                "character_name": extra.get("character_name") or "",
                "title": extra.get("title") or "",
                "message_count": 0,
            }
        grouped[cid]["message_count"] = int(grouped[cid]["message_count"] or 0) + 1
        if not grouped[cid]["character_id"]:
            grouped[cid]["character_id"] = _gdpr_character_id(row)
        title = str(row.get("name") or row.get("title") or row.get("chat_name") or "").strip()
        if title and not grouped[cid]["title"]:
            grouped[cid]["title"] = title
    groups: List[Dict[str, Any]] = []
    for cid in order:
        g = grouped[cid]
        g["character_name"] = names.get(str(g.get("character_id") or "")) or ""
        if not g["title"]:
            g["title"] = g["character_name"] or "Imported chat"
        groups.append(g)
    if not groups:
        _error("No chats found in that Character.AI GDPR ZIP.")
    return groups, names, user_name, warnings


def _byaf_index(raw: bytes) -> Tuple[List[Dict[str, Any]], str, str, List[str]]:
    zf = _open_zip(raw)
    warnings: List[str] = []
    char_name = "Imported character"
    persona = ""
    char_member = next(
        (
            n
            for n in zf.namelist()
            if n.replace("\\", "/").lower().endswith("/character.json")
            or n.replace("\\", "/").lower() == "character.json"
        ),
        "",
    )
    if char_member:
        ch = _read_zip_json(zf, char_member)
        if isinstance(ch, dict):
            char_name = str(ch.get("displayName") or ch.get("name") or char_name).strip() or char_name
            persona = str(ch.get("persona") or "").strip()
    scenarios: List[Dict[str, Any]] = []
    for member in zf.namelist():
        path = member.replace("\\", "/")
        low = path.lower()
        if "/scenarios/" not in f"/{low}" and not low.startswith("scenarios/"):
            continue
        if not low.endswith(".json"):
            continue
        obj = _read_zip_json(zf, member)
        if not isinstance(obj, dict):
            continue
        msgs = obj.get("messages")
        first = obj.get("firstMessages")
        n = (len(msgs) if isinstance(msgs, list) else 0) + (
            len(first) if isinstance(first, list) else 0
        )
        scenarios.append(
            {
                "member": member,
                "title": str(obj.get("title") or "").strip(),
                "message_count": n,
            }
        )
    if not scenarios:
        _error("Backyard .byaf archive has no scenario chats.")
    return scenarios, char_name, persona, warnings


def _byaf_messages(obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    first = obj.get("firstMessages")
    if isinstance(first, list):
        for row in first:
            if not isinstance(row, dict):
                continue
            text = str(row.get("text") or "").strip()
            if text:
                out.append({"is_user": False, "name": "", "text": text})
    msgs = obj.get("messages")
    if isinstance(msgs, list):
        for row in msgs:
            if not isinstance(row, dict):
                continue
            kind = str(row.get("type") or "").strip().lower()
            if kind == "human":
                text = str(row.get("text") or "").strip()
                if text:
                    out.append({"is_user": True, "name": "You", "text": text})
            elif kind == "ai":
                text = _byaf_ai_text(row)
                if text:
                    out.append({"is_user": False, "name": "", "text": text})
    return out


def _byaf_ai_text(row: Dict[str, Any]) -> str:
    outputs = row.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        return str(row.get("text") or "").strip()
    chosen: Optional[Dict[str, Any]] = None
    for item in outputs:
        if not isinstance(item, dict):
            continue
        if chosen is None:
            chosen = item
        if item.get("activeTimestamp"):
            chosen = item
    if not isinstance(chosen, dict):
        return ""
    return str(chosen.get("text") or "").strip()


def _gdpr_turn_rows(obj: Any) -> List[Any]:
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for key in ("messages", "turns", "chats", "data", "results"):
            val = obj.get(key)
            if isinstance(val, list):
                return val
            if isinstance(val, dict):
                nested = val.get("messages") or val.get("turns")
                if isinstance(nested, list):
                    return nested
        flat: List[Any] = []
        for key, val in obj.items():
            if not isinstance(val, list):
                continue
            for row in val:
                if not isinstance(row, dict):
                    continue
                item = dict(row)
                item.setdefault("chat_id", key)
                flat.append(item)
        if flat:
            return flat
    return []


def _gdpr_chat_meta(obj: Any) -> Dict[str, Dict[str, str]]:
    rows: List[Any] = []
    if isinstance(obj, list):
        rows = obj
    elif isinstance(obj, dict):
        for key in ("chats", "conversations", "results", "data"):
            val = obj.get(key)
            if isinstance(val, list):
                rows = val
                break
        if not rows:
            rows = [obj]
    out: Dict[str, Dict[str, str]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("chat_id") or row.get("chatId") or row.get("id") or "").strip()
        if not cid:
            continue
        out[cid] = {
            "title": str(row.get("name") or row.get("title") or row.get("chat_name") or "").strip(),
            "character_id": str(row.get("character_id") or row.get("characterId") or "").strip(),
            "character_name": str(row.get("character_name") or row.get("characterName") or "").strip(),
        }
    return out


def _gdpr_chat_id(row: Dict[str, Any]) -> str:
    for key in ("chat_id", "chatId", "conversation_id", "history_id"):
        val = row.get(key)
        if val:
            return str(val)
    chat = row.get("chat")
    if isinstance(chat, dict):
        for key in ("chat_id", "chatId", "id"):
            if chat.get(key):
                return str(chat[key])
    return ""


def _gdpr_character_id(row: Dict[str, Any]) -> str:
    for key in ("character_id", "characterId"):
        val = row.get(key)
        if val:
            return str(val)
    chat = row.get("chat")
    if isinstance(chat, dict) and chat.get("character_id"):
        return str(chat["character_id"])
    author = row.get("author")
    if isinstance(author, dict) and not author.get("is_human") and author.get("author_id"):
        return str(author["author_id"])
    return ""


def _gdpr_text(row: Dict[str, Any]) -> str:
    cands = row.get("candidates")
    if isinstance(cands, list):
        final = None
        first = None
        for c in cands:
            if not isinstance(c, dict):
                continue
            body = str(c.get("raw_content") or c.get("text") or "").strip()
            if not body:
                continue
            if first is None:
                first = body
            if c.get("is_final") or c.get("is_primary"):
                final = body
        if final or first:
            return str(final or first)
    for key in ("raw_content", "text", "mes", "content", "message"):
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    turn = row.get("turn")
    if isinstance(turn, dict):
        return _gdpr_text(turn)
    return ""


def _gdpr_is_user(row: Dict[str, Any]) -> bool:
    author = row.get("author")
    if isinstance(author, dict):
        if "is_human" in author:
            return bool(author.get("is_human"))
        role = str(author.get("role") or author.get("author_type") or "").lower()
        if "human" in role or role in {"user", "you"}:
            return True
        if "character" in role or role in {"ai", "assistant", "bot"}:
            return False
    if "is_human" in row:
        return bool(row.get("is_human"))
    if "is_user" in row:
        return bool(row.get("is_user"))
    return False


def _gdpr_character_names(obj: Any) -> Dict[str, str]:
    rows: List[Any] = []
    if isinstance(obj, list):
        rows = obj
    elif isinstance(obj, dict):
        for key in ("characters", "results", "data"):
            val = obj.get(key)
            if isinstance(val, list):
                rows = val
                break
        if not rows:
            rows = [obj]
    out: Dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid = str(
            row.get("id")
            or row.get("external_id")
            or row.get("character_id")
            or ""
        ).strip()
        name = str(
            row.get("name")
            or row.get("participant__name")
            or row.get("title")
            or ""
        ).strip()
        if cid and name:
            out[cid] = name
    return out


def _gdpr_user_name(obj: Any) -> str:
    if isinstance(obj, dict):
        for key in ("username", "user_name", "first_name", "name"):
            val = str(obj.get(key) or "").strip()
            if val:
                return val
        user = obj.get("user")
        if isinstance(user, dict):
            return _gdpr_user_name(user)
    return "You"


def _open_zip(raw: bytes) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw or b""))
    except zipfile.BadZipFile as ex:
        _error("That archive is not a valid ZIP.", ex)
    _assert_zip_safe(zf)
    return zf


def _zip_member_names(raw: bytes) -> List[str]:
    zf = zipfile.ZipFile(io.BytesIO(raw or b""))
    return [n.replace("\\", "/") for n in zf.namelist()]


def _assert_zip_safe(
    zf: zipfile.ZipFile,
    *,
    max_file: int = MAX_UNCOMPRESSED_FILE,
    max_total: int = MAX_UNCOMPRESSED_TOTAL,
) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        _error(
            f"Archive has too many files ({len(infos)}). Max is {MAX_ZIP_MEMBERS}."
        )
    total = 0
    for info in infos:
        name = (info.filename or "").replace("\\", "/")
        if name.startswith("/") or name.startswith("\\"):
            _error("Unsafe path in archive.")
        parts = [p for p in name.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            _error("Unsafe path in archive.")
        size = int(info.file_size or 0)
        if size > max_file:
            _error("A file inside the archive is too large to import.")
        total += size
        if total > max_total:
            _error("Archive is too large to import.")


def _find_member(zf: zipfile.ZipFile, suffix: str) -> str:
    want = suffix.lower()
    for name in zf.namelist():
        path = name.replace("\\", "/").lower()
        if path.endswith("/" + want) or path == want:
            return name
    return ""


def _read_zip_json(zf: zipfile.ZipFile, member: str) -> Any:
    if not member:
        return None
    try:
        with zf.open(member, "r") as fh:
            raw = fh.read()
    except Exception as ex:
        _error(f"Could not read {member} from the archive.", ex)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as ex:
        _error(f"{member} is not valid JSON.", ex)
