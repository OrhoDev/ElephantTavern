"""ESE submodule."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from engine.memory_store import bulk_set_attributes
from engine.vitals_apply import severity_to_hp_delta

from engine.ese.work import _resolve_session_entity_id

_COMBAT_MILESTONE_HINTS = (
    "fight",
    "battle",
    "combat",
    "attack",
    "defeated",
    "struck",
    "wounded",
    "killed",
)

_HOSTILE_VALENCES = frozenset({"negative", "hostile"})
_HOSTILE_PREDICATE_FRAGMENTS = (
    "hostile",
    "enemy",
    "hates",
    "attacking",
    "threatens",
)


def _norm_condition(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    if not s or s.lower() in ("none", "null", ""):
        return None
    return s


def _hostile_relation_valence(change: Dict[str, Any]) -> bool:
    valence = str(change.get("valence") or "").strip().lower()
    return valence in _HOSTILE_VALENCES


def _is_hostile_relation(change: Dict[str, Any]) -> bool:
    """Backward-compatible alias; valence only (no predicate substring hints)."""
    return _hostile_relation_valence(change)


def _is_combat_milestone(content: str) -> bool:
    low = str(content or "").strip().lower()
    if not low:
        return False
    return any(hint in low for hint in _COMBAT_MILESTONE_HINTS)


def _vitals_signals_combat(change: Dict[str, Any], context: Dict[str, Any]) -> bool:
    from engine.context import get_active_character

    entity_name = change.get("entity")
    target = get_active_character(context, str(entity_name or ""))
    if not target:
        return False
    severity = str(change.get("impact_severity") or "none").strip().lower()
    if severity not in ("none", ""):
        hp_delta = severity_to_hp_delta(severity, target, context)
        if hp_delta != 0:
            return True
    try:
        ce_delta = int(change.get("ce_delta") or 0)
    except (TypeError, ValueError):
        ce_delta = 0
    if ce_delta != 0:
        return True
    if _norm_condition(change.get("condition_applied")):
        return True
    return False

def _write_combat_active_attr(
    context: Dict[str, Any],
    active: bool,
    *,
    session_id: Optional[int],
    turn_number: int,
    conn: Optional[sqlite3.Connection] = None,
) -> None:
    """Persist ``session.combat_active`` without assigning RAM combat state."""
    if not session_id:
        return
    entity_id = _resolve_session_entity_id(context, conn=conn, session_id=session_id)
    if not entity_id:
        return
    bulk_set_attributes(
        [
            {
                "entity_id": entity_id,
                "key": "session.combat_active",
                "value": bool(active),
                "value_type": "bool",
                "confidence": 1.0,
                "source": "ese",
                "session_id": session_id,
                "turn_number": turn_number,
            }
        ],
        conn=conn,
    )


def _derive_combat_active(
    applied_ops: List[Dict[str, Any]],
    context: Dict[str, Any],
    *,
    social_mode: bool,
) -> Optional[bool]:
    """Return explicit combat_active write, or None to leave unchanged."""
    explicit: Optional[bool] = None
    combat_signal = False
    hostile_relation = False

    for op in applied_ops:
        op_type = op.get("type")
        if op_type == "combat_state":
            explicit = bool(op.get("combat_active"))
        elif op_type == "vitals_delta" and _vitals_signals_combat(op, context):
            combat_signal = True
        elif op_type == "milestone" and _is_combat_milestone(str(op.get("content") or "")):
            combat_signal = True
        elif op_type == "relation" and _is_hostile_relation(op):
            hostile_relation = True

    if explicit is not None:
        if explicit is False:
            context.pop("_combat_manual", None)
        return explicit
    if combat_signal:
        return True
    if social_mode and not hostile_relation:
        # /combat on is sticky until /combat off or an explicit combat_state false.
        if context.get("_combat_manual"):
            return None
        return False
    return None
