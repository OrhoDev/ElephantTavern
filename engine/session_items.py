"""Session-scoped item rows (emergent props not authored in Studio items.json)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_MAX_SESSION_ITEMS = 50

_CLOSED_TRANSFER_OBJECT_RE = re.compile(
    r"(?ix)"
    r"\b(?:handed|handing)\s+(?:(?:him|her|them|me|you)\s+)?the\s+"
    r"([A-Za-z][\w'’-]{1,48})"
    r"|\bpicked\s+up\s+the\s+([A-Za-z][\w'’-]{1,48})"
)

# A named object leaving the floor. One bare word (key, ring, pay) is not an object.
_EXPLICIT_PICKUP_RE = re.compile(
    r"(?ix)\b(?:picks?\s+up|picked\s+up)\s+(?:the|a|an)\s+"
    r"("
    r"[A-Za-z][\w'’-]{1,40}"
    r"(?:\s+(?!from\b|into\b|and\b|off\b|onto\b|then\b)[A-Za-z][\w'’-]{1,40}){0,5}"
    r")"
    r"(?=\s+(?:from|into|and|off|onto|then)\b|[.!,]|$)"
)


def inventory_emergent_enabled(context: Optional[Dict[str, Any]]) -> bool:
    systems = (context or {}).get("systems") or {}
    if not systems.get("inventory", True):
        return False
    return bool(systems.get("inventory_emergent", True))


def explicit_pickup_extraction(
    message: str,
    names: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """One inventory gain when a sentence names who picks up a multi-word object.

    Used only after the extractor returns no surviving changes. A single bare word
    (``key``, ``ring``, ``pay``) is not an object and returns nothing.
    """
    text = str(message or "").strip()
    match = _EXPLICIT_PICKUP_RE.search(text)
    if not match:
        return None
    words = [w.strip(".,") for w in match.group(1).split() if w.strip(".,")]
    if not words:
        return None
    if len(words) == 1:
        from engine.story_objects import bare_mint_token

        if bare_mint_token(words[0]):
            return None
    token = "_".join(w.lower() for w in words)
    roster = [str(n).strip() for n in (names or []) if str(n).strip()]
    head = text[: match.start()]
    subject = ""
    for name in roster:
        if re.search(rf"(?i)\b{re.escape(name)}\b", head):
            subject = name
            break
    if not subject and len(roster) == 1:
        subject = roster[0]
    if not subject:
        return None
    return {
        "type": "attribute",
        "entity": subject,
        "attribute": f"inventory.{token}",
        "new_value": True,
        "confidence": 1.0,
    }


def maybe_mint_player_line_transfer(
    context: Optional[Dict[str, Any]],
    user_input: str = "",
) -> Optional[Dict[str, Any]]:
    """Mint or stack the object of a handed/picked-up phrase on the player line.

    Call only when the analyst errored or never ran. ``pay``, ``take``, ``key``,
    and ``ring`` alone do not authorize a mint.
    """
    if not isinstance(context, dict) or not inventory_emergent_enabled(context):
        return None
    match = _CLOSED_TRANSFER_OBJECT_RE.search(str(user_input or ""))
    if not match:
        return None
    token = next((g for g in match.groups() if g), "").strip()
    if not token:
        return None
    from engine.inventory import add_item, resolve_catalog_item_key

    catalog = effective_items_catalog(context)
    item_id = resolve_catalog_item_key(catalog, token)
    minted = False
    if not item_id:
        try:
            turn_number = int(context.get("turn_count") or 0)
        except (TypeError, ValueError):
            turn_number = 0
        row = register_session_item(context, token, turn_number=turn_number)
        if not row:
            return None
        item_id = str(row.get("id") or "")
        minted = True
        catalog = effective_items_catalog(context)
    if not item_id:
        return None
    uid = str(context.get("user_character") or "").strip().lower()
    player = None
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        if char.get("is_player") or str(char.get("type") or "") == "persona":
            player = char
            break
        cid = str(char.get("character_id") or char.get("char_key") or "").strip().lower()
        if uid and cid == uid:
            player = char
            break
    if not isinstance(player, dict):
        return None
    entry = catalog.get(item_id) if isinstance(catalog, dict) else None
    label = str((entry or {}).get("name") or _display_name(token))
    add_item(player, {"id": item_id, "name": label, "qty": 1}, catalog=catalog)
    return {"item_id": item_id, "token": token, "session_minted": minted}


def _slug_id(label: str) -> str:
    from engine.inventory import ascii_slug

    return f"session-{ascii_slug(label, limit=72) or 'item'}"


def _display_name(token: str) -> str:
    """Human label for an emergent item — title-case, never raw snake_case."""
    from engine.inventory import humanize_item_slug

    t = str(token or "").strip()
    if not t:
        return "Item"
    # humanize_item_slug title-cases hyphen/underscore tokens; spaced lowercase
    # phrases (after a prior replace) still need the same treatment.
    name = humanize_item_slug(t)
    spaced = re.sub(r"\s+", " ", t.replace("_", " ").replace("-", " ")).strip()
    if spaced and name.casefold() == spaced.casefold() and not any(ch.isupper() for ch in name):
        name = " ".join(part.capitalize() for part in spaced.split() if part)
    return (name or "Item")[:80]


def session_items_list(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = context.get("session_items")
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict)]


def register_session_item(
    context: Dict[str, Any],
    spec: str,
    *,
    turn_number: int = 0,
    display_name: str = "",
) -> Optional[Dict[str, Any]]:
    """Mint or return an existing session item row for ``spec`` (analyst token or name)."""
    from engine.inventory import item_key, resolve_catalog_item_key

    token = str(spec or "").strip()
    if not token:
        return None
    sm = context.get("state_manager")
    base = getattr(sm, "items_catalog", None) or {}
    if isinstance(base, dict) and resolve_catalog_item_key(base, token):
        return None

    rows = session_items_list(context)
    needle = item_key(token)
    for row in rows:
        # Whole id only. A leading session- prefix still resolves the mint
        # spec; a character substring does not (``ring`` ≠ spring-latch).
        if needle and needle in {item_key(row.get("id")), item_key(row.get("name"))}:
            return row

    name = _display_name(display_name or token)
    new_id = _slug_id(name if len(name) > 3 else token)
    existing_ids = {str(r.get("id") or "") for r in rows}
    suffix = 2
    base_id = new_id
    while new_id in existing_ids:
        new_id = f"{base_id}-{suffix}"
        suffix += 1

    row = {
        "id": new_id,
        "name": name,
        "minted_turn": int(turn_number or context.get("turn_count") or 0),
        "session_only": True,
    }
    rows = rows + [row]
    context["session_items"] = rows[-_MAX_SESSION_ITEMS:]
    return row


def adopt_pocket_item(context: Dict[str, Any], row: Dict[str, Any], *, turn_number: int = 0) -> str:
    """Put a carried item the catalogs do not know (``/give``, an old mint) on file."""
    iid = str(row.get("id") or "").strip()
    if not iid:
        return ""
    rows = [r for r in session_items_list(context) if str(r.get("id") or "") != iid]
    rows.append({
        "id": iid,
        "name": str(row.get("name") or _display_name(iid)),
        "minted_turn": int(turn_number or context.get("turn_count") or 0),
        "session_only": True,
    })
    context["session_items"] = rows[-_MAX_SESSION_ITEMS:]
    return iid


def known_item_id(
    context: Dict[str, Any],
    spec: str,
    *,
    holder: Optional[Dict[str, Any]] = None,
) -> str:
    """The one id for an item, whatever this line called it. Empty when it is new.

    The holder's pocket comes first, then the catalogs, then a story card's
    current or former name (a silver necklace that turned out to be gold), then
    anyone else's pocket.
    """
    from engine.inventory import pocket_row, resolve_catalog_item_key
    from engine.story_objects import catalog_id_for_name

    token = re.sub(r"(?i)^session[\s_-]+(?=\S)", "", str(spec or "").strip())
    if not token:
        return ""
    held = pocket_row(holder, token)
    if held:
        return str(held.get("id") or "")
    catalog = effective_items_catalog(context)
    found = resolve_catalog_item_key(catalog, str(spec)) or resolve_catalog_item_key(
        catalog, f"session-{token}"
    ) or resolve_catalog_item_key(catalog, token)
    if found:
        return str(found)
    carded = catalog_id_for_name(context, token)
    if carded:
        return carded
    for char in context.get("characters") or []:
        row = pocket_row(char, token) if isinstance(char, dict) else None
        if row:
            return str(row.get("id") or "")
    return ""


def session_items_as_catalog(context: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for row in session_items_list(context):
        iid = str(row.get("id") or "").strip()
        if not iid:
            continue
        out[iid] = {
            "id": iid,
            "name": str(row.get("name") or iid),
            "description": str(row.get("notes") or "").strip(),
            "session_only": True,
        }
    return out


def effective_items_catalog(context: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    sm = context.get("state_manager")
    base = getattr(sm, "items_catalog", None) if sm is not None else None
    merged: Dict[str, Dict[str, Any]] = {}
    if isinstance(base, dict):
        merged.update(base)
    merged.update(session_items_as_catalog(context))
    return merged
