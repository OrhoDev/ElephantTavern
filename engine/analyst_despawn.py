"""Conservative scene-exit despawn injection (occupancy handles site travel)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.analyst_extract import _entity_named_in_text
from engine.location_context import extract_explicit_location_label
from engine.scene_roster import resolve_world_entity_key

# Same-site walk-off language — not macro travel (occupancy / explicit_location_move).
_EXIT_VERB_RE = re.compile(
    r"(?ix)"
    r"\b("
    r"walks?\s+away|walked\s+away|walking\s+away|"
    r"storms?\s+out|stormed\s+out|"
    r"heads?\s+out|headed\s+out|"
    r"exits?|exited|leaving|left\s+the\s+(?:room|table|booth|bar|diner|shop)|"
    r"slips?\s+out|slipped\s+out|"
    r"departs?|departed|"
    r"turns?\s+and\s+leaves?|turned\s+and\s+left"
    r")\b"
)


def _roster_exit_candidates(context: Dict[str, Any]) -> List[tuple[str, str]]:
    """(display_name, world_key) for non-player characters still in scene."""
    from engine.context import is_session_player

    out: List[tuple[str, str]] = []
    for row in context.get("characters") or []:
        if not isinstance(row, dict):
            continue
        if is_session_player(row, context):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        key = str(
            row.get("character_id") or row.get("char_key") or row.get("name") or ""
        ).strip()
        if not key:
            continue
        world_key = resolve_world_entity_key(key, context) or key
        out.append((name, world_key))
    return out


def estimate_scene_exit_despawns(
    message: str,
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Return despawn_entity ops when prose clearly removes someone from the scene."""
    if not isinstance(context, dict):
        return []
    blob = str(message or "").strip()
    if not blob:
        return []
    if extract_explicit_location_label(blob, context):
        return []

    user_input = str(context.get("_turn_user_input") or "")
    travel_blob = f"{user_input}\n{blob}"
    if extract_explicit_location_label(travel_blob, context):
        return []

    lower = blob.lower()
    if not _EXIT_VERB_RE.search(lower):
        return []

    ops: List[Dict[str, Any]] = []
    for display, world_key in _roster_exit_candidates(context):
        if not _entity_named_in_text(display, lower):
            continue
        idx = lower.find(display.lower())
        window = lower[max(0, idx - 80): min(len(lower), idx + len(display) + 120)]
        if not _EXIT_VERB_RE.search(window):
            continue
        ops.append(
            {
                "type": "despawn_entity",
                "entity_id": world_key,
                "confidence": 0.9,
                "evidence": "python_scene_exit",
                "source": "python_heuristic",
            }
        )
    return ops


def maybe_inject_scene_despawn(
    message: str,
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    rows = list(extractions or [])
    existing = {
        str(e.get("entity_id") or "").strip().lower()
        for e in rows
        if isinstance(e, dict) and str(e.get("type") or "") == "despawn_entity"
    }
    for op in estimate_scene_exit_despawns(message, context):
        eid = str(op.get("entity_id") or "").strip().lower()
        if not eid or eid in existing:
            continue
        rows.append(op)
        existing.add(eid)
    return rows
