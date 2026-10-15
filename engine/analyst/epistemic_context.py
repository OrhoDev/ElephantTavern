"""Analyst prompt blocks and catalogs for secrets vs knowledge vs NCE lore mutes."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

_MAX_LORE_LINES = 80
_MAX_LORE_CHARS = 3000


def _state_manager_nce(context: Optional[Dict[str, Any]]):
    if not isinstance(context, dict):
        return None
    sm = context.get("state_manager")
    return getattr(sm, "nce", None) if sm is not None else None


def authored_secret_catalog(context: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    from engine.secrets import authored_secrets

    out: List[Dict[str, str]] = []
    for row in authored_secrets(context) if isinstance(context, dict) else []:
        sid = str(row.get("id") or "").strip()
        if not sid:
            continue
        body = str(row.get("body") or "").strip()
        label = (body[:72] + "…") if len(body) > 72 else body
        out.append({"id": sid, "label": label or sid})
    return out


def authored_secret_id_map(context: Optional[Dict[str, Any]]) -> Dict[str, str]:
    return {row["id"].lower(): row["id"] for row in authored_secret_catalog(context)}


def nce_lore_catalog(context: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    from engine.nce.session_overrides import muted_entry_ids

    nce = _state_manager_nce(context)
    if nce is None:
        return []
    muted = muted_entry_ids(context)
    out: List[Dict[str, str]] = []
    for entry in getattr(nce, "entries", None) or []:
        if not getattr(entry, "enabled", True):
            continue
        eid = str(getattr(entry, "id", "") or "").strip()
        if not eid or eid in muted:
            continue
        title = str(getattr(entry, "title", "") or "").strip() or eid
        out.append({"id": eid, "title": title})
    return out


def nce_enabled_entry_id_set(context: Optional[Dict[str, Any]]) -> Set[str]:
    return {row["id"] for row in nce_lore_catalog(context)}


def build_secrets_prompt_block(context: Optional[Dict[str, Any]]) -> str:
    rows = authored_secret_catalog(context)
    if not rows:
        return ""
    lines = [
        "\nAUTHORED SECRETS (use secret_discover when prose clearly reveals one to a character; "
        "secret_id verbatim):\n"
    ]
    for row in rows[:120]:
        lines.append(f"- {row['id']}" + (f" — {row['label']}" if row.get("label") else ""))
    return "\n".join(lines) + "\n"


def build_nce_lore_prompt_block(context: Optional[Dict[str, Any]]) -> str:
    rows = nce_lore_catalog(context)
    if not rows:
        return ""
    lines = [
        "\nNCE LORE (lore_invalidate.entry_ids verbatim when narration permanently contradicts an entry; "
        "max 1/turn):\n"
    ]
    used = 0
    for row in rows:
        line = f"- {row['title']} | id={row['id']}"
        if used + len(line) + 1 > _MAX_LORE_CHARS or used >= _MAX_LORE_LINES:
            break
        lines.append(line)
        used += 1
    return "\n".join(lines) + "\n"
