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
    from engine.secrets import authored_secrets, session_secrets

    out: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(sid: str) -> None:
        key = sid.casefold()
        if not sid or key in seen:
            return
        seen.add(key)
        # Opaque token for the model. Ids and bodies stay off the prompt.
        out.append({"id": sid, "token": f"s{len(out) + 1}"})

    if isinstance(context, dict):
        for row in authored_secrets(context):
            _add(str(row.get("id") or "").strip())
        for row in session_secrets(context):
            _add(str(row.get("id") or "").strip())
    return out


def authored_secret_id_map(context: Optional[Dict[str, Any]]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for row in authored_secret_catalog(context):
        sid = row["id"]
        mapping[sid.lower()] = sid
        token = str(row.get("token") or "").strip()
        if token:
            mapping[token.lower()] = sid
    return mapping


def overheard_secret_rows(context: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Token and text of the secrets somebody here could be told. The rest never reach a model."""
    from engine.secrets import overheard_secrets

    tokens = {row["id"].casefold(): row["token"] for row in authored_secret_catalog(context)}
    rows = []
    for secret in overheard_secrets(context):
        token = tokens.get(str(secret.get("id") or "").casefold())
        if token:
            rows.append({"token": token, "body": " ".join(str(secret.get("body") or "").split())[:300]})
    return rows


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
    if not isinstance(context, dict):
        return ""
    rows = overheard_secret_rows(context)
    lines = [""]
    if rows:
        lines.append(
            "SECRETS THE PLAYER KNOWS (secret_discover when somebody here is told one of these in this turn: "
            "entity is who heard it, secret_id is the token)."
        )
        lines.extend(f"- {row['token']}: {row['body']}" for row in rows[:40])
    lines.append(
        "secret_invent: a new fact about the world or an NPC. "
        "Keys: type secret_invent, about (world or that NPC's name), "
        "body (the spoken fact), audiences (roster names who heard it). "
        "Never the player character's backstory or motives."
    )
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
