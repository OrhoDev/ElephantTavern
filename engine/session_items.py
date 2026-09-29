"""Session-scoped item rows (emergent props not authored in Studio items.json)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_MAX_SESSION_ITEMS = 50

_ITEM_TRANSFER_RE = re.compile(
    r"(?ix)"
    r"\b(?:"
    r"buy|bought|purchase|paid|pay|give|gave|hand|handed|hold|holding|"
    r"pick\s+up|picked\s+up|obtain|obtained|receive|received|gift|gifted|"
    r"put\s+in|bag|basket|carry|carries|carrying|take|took|grab|grabbed|"
    r"drop|dropped|lose|lost|sell|sold|discard|discarded|"
    r"sweater|jacket|weapon|sword|charm|vial|potion|key|ring|coin"
    r")\b"
)


def inventory_emergent_enabled(context: Optional[Dict[str, Any]]) -> bool:
    systems = (context or {}).get("systems") or {}
    if not systems.get("inventory", True):
        return False
    return bool(systems.get("inventory_emergent", True))


def item_transfer_material_hint(context: Optional[Dict[str, Any]]) -> bool:
    """Conservative: durable possession should follow a clear transfer beat."""
    ctx = context or {}
    parts = [
        str(ctx.get("_turn_user_input") or ""),
        str(ctx.get("_turn_narration") or ""),
    ]
    hist = ctx.get("history") or []
    if isinstance(hist, list) and hist:
        last = hist[-1] if isinstance(hist[-1], dict) else {}
        parts.append(str(last.get("narration_text") or last.get("narration") or ""))
    blob = "\n".join(p for p in parts if p.strip())
    return bool(blob.strip()) and bool(_ITEM_TRANSFER_RE.search(blob))


def _slug_id(label: str) -> str:
    raw = re.sub(r"[^a-z0-9]+", "-", str(label or "").strip().lower()).strip("-")
    raw = raw[:72] or "item"
    return f"session-{raw}"


def _display_name(token: str) -> str:
    t = str(token or "").strip().replace("_", " ").replace("-", " ")
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return "Item"
    return t[:80]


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
) -> Optional[Dict[str, Any]]:
    """Mint or return an existing session item row for ``spec`` (analyst token or name)."""
    from engine.inventory import resolve_catalog_item_key

    token = str(spec or "").strip()
    if not token:
        return None
    sm = context.get("state_manager")
    base = getattr(sm, "items_catalog", None) or {}
    if isinstance(base, dict) and resolve_catalog_item_key(base, token):
        return None

    rows = session_items_list(context)
    needle = re.sub(r"[^a-z0-9]", "", token.lower())
    for row in rows:
        rid = str(row.get("id") or "")
        if needle and needle in re.sub(r"[^a-z0-9]", "", rid.lower()):
            return row
        if needle and needle == re.sub(r"[^a-z0-9]", "", str(row.get("name") or "").lower()):
            return row

    name = _display_name(token)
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
