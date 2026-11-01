"""Facts one character may act on that the scene does not share.

The social map stays the public record. This is the holder-scoped read: the
planner sees it under that person. The shared narrator does not get private
memos or unrevealed bodies. A disclose, a discovery, or a wider relation
visibility moves the fact into the shared blocks.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.relation_visibility import (
    character_knows_relation,
    relation_visible_in_shared_prompt,
)
from engine.secrets import (
    character_is_audience,
    discoveries_from_context,
    format_secret_lines,
    secrets_for_character,
    session_player_character,
)


def _player_knows_secret(context: dict, secret: Dict[str, Any]) -> bool:
    from engine.secrets import effective_audiences, is_world_audience

    player = session_player_character(context)
    discoveries = discoveries_from_context(context)
    audiences = effective_audiences(secret, discoveries)
    if is_world_audience(audiences):
        return True
    return character_is_audience(secret, player, discoveries=discoveries)


def private_secrets_for_character(context: dict, character: Optional[dict]) -> List[Dict[str, Any]]:
    if not isinstance(character, dict):
        return []
    return [
        secret
        for secret in secrets_for_character(context, character)
        if not _player_knows_secret(context, secret)
    ]


def private_relations_for_character(
    context: dict,
    character: Optional[dict],
    rows: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    if not isinstance(character, dict):
        return []
    if rows is None:
        from engine.memory_store import get_active_relations

        rows = get_active_relations(context.get("memory_session_id"), context) or []
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not character_knows_relation(row, character):
            continue
        if relation_visible_in_shared_prompt(row, context):
            continue
        out.append(row)
    return out


def _relation_line(row: Dict[str, Any]) -> str:
    pred = str(row.get("predicate") or "related").strip()
    obj = str(row.get("object") or "").strip()
    memo = str(row.get("memo") or "").strip()
    edge = f"{pred} {obj}".strip()
    if memo:
        return f"- {edge} — {memo}"
    return f"- {edge}"


def holder_private_text(
    context: dict,
    character: Optional[dict],
    *,
    include_secret_bodies: bool = True,
    include_private_memos: bool = True,
) -> str:
    """What this person knows that the shared scene blocks do not include.

    Intent (per-NPC) may include authored secret bodies and private memos.
    The shared narrator must not — one mouth writes every line.
    """
    parts: List[str] = []
    if include_secret_bodies:
        from engine.analyst.epistemic_context import authored_secret_catalog

        token_by_id = {
            row["id"]: row["token"]
            for row in authored_secret_catalog(context)
            if row.get("id") and row.get("token")
        }
        secret_text = format_secret_lines(
            private_secrets_for_character(context, character),
            heading="Secrets",
            token_by_id=token_by_id,
        )
        if secret_text:
            parts.append(secret_text)
    if include_private_memos:
        rel_lines = [_relation_line(row) for row in private_relations_for_character(context, character)]
        rel_lines = [line for line in rel_lines if line.strip() != "-"]
        if rel_lines:
            parts.append("**Relationships:**\n" + "\n".join(rel_lines))
    return "\n".join(parts)


def narrator_private_knowledge(context: dict) -> str:
    """Holder-labeled facts for the narrator. Empty when nothing is private."""
    from engine.context.runtime import is_session_player

    if not isinstance(context, dict):
        return ""
    blocks: List[str] = []
    for char in context.get("characters") or []:
        if not isinstance(char, dict) or is_session_player(char, context):
            continue
        text = holder_private_text(
            context,
            char,
            include_secret_bodies=False,
            include_private_memos=False,
        )
        if not text:
            continue
        name = str(char.get("name") or "Someone").strip() or "Someone"
        blocks.append(f"{name} knows, and the others do not:\n{text}")
    if not blocks:
        return ""
    blocks.append(
        "Only the named person may act on what they know. "
        "Do not show anyone else learning it, hinting at it, or confirming it."
    )
    return "\n\n".join(blocks)
