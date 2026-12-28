"""Who may know a live relation. The audience is the rule, not a prompt instruction.

``public`` is the world: every shared prompt and combat may use the edge.
``acknowledged`` is the two endpoints. ``secret`` is the subject only.
Missing or unknown values stay ``public`` so older rows keep today's behavior.
Shared narrator and planner prompts receive an edge only when it is public or
the session player is in the audience. A character-scoped read is separate.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

PUBLIC = "public"
ACKNOWLEDGED = "acknowledged"
SECRET = "secret"
VISIBILITIES = frozenset({PUBLIC, ACKNOWLEDGED, SECRET})


def normalize_visibility(raw: Any) -> str:
    token = str(raw or "").strip().lower()
    if token in {"secret", "private", "hidden"}:
        return SECRET
    if token in {"acknowledged", "mutual", "shared"}:
        return ACKNOWLEDGED
    return PUBLIC


def relation_audiences(row: Optional[Dict[str, Any]]) -> List[str]:
    if not isinstance(row, dict):
        return ["world"]
    visibility = normalize_visibility(row.get("visibility"))
    if visibility == PUBLIC:
        return ["world"]
    subject = str(row.get("subject") or "").strip()
    obj = str(row.get("object") or "").strip()
    if visibility == SECRET:
        return [subject] if subject else []
    names: List[str] = []
    for name in (subject, obj):
        if name and name.lower() not in {n.lower() for n in names}:
            names.append(name)
    return names


def character_knows_relation(row: Dict[str, Any], character: Optional[dict]) -> bool:
    from engine.secrets import is_world_audience, token_matches_character

    audiences = relation_audiences(row)
    if is_world_audience(audiences):
        return True
    return any(token_matches_character(token, character) for token in audiences)


def relation_visible_in_shared_prompt(row: Dict[str, Any], context: Optional[dict]) -> bool:
    """True when the narrator and the shared planner may be shown this edge."""
    if normalize_visibility(row.get("visibility")) == PUBLIC:
        return True
    from engine.secrets import session_player_character

    player = session_player_character(context if isinstance(context, dict) else None)
    if not player:
        return False
    return character_knows_relation(row, player)


def relations_for_character(
    rows: Iterable[Dict[str, Any]],
    character: Optional[dict],
) -> List[Dict[str, Any]]:
    return [row for row in rows or [] if isinstance(row, dict) and character_knows_relation(row, character)]


def shared_prompt_relations(
    rows: Iterable[Dict[str, Any]],
    context: Optional[dict],
) -> List[Dict[str, Any]]:
    """Edges between people that this prompt may show.

    ``holds`` is the pocket. Inventory and ``<story_objects>`` already show it, under
    the item's name and not its internal one, and a full pocket would fill the
    capped relation block ahead of every real relationship.
    """
    return [
        row
        for row in rows or []
        if isinstance(row, dict)
        and str(row.get("predicate") or "").strip().lower() != "holds"
        and relation_visible_in_shared_prompt(row, context)
    ]
