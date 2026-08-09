"""
Allowlisted analyst attribute keys and prompt-state filtering.

Analyst extractions must use coarse, durable keys only. Micro-narration fields
(jaw_position, eye_movement, etc.) are rejected at parse time and omitted from
the deterministic state block even if legacy rows exist in SQLite.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Exact keys the analyst may commit (category.attribute).
ALLOWED_EXACT_KEYS = frozenset({
    "status.emotional_state",
    "status.mood",
    "status.condition",
    "status.form",
    "status.conditions",
    "location.current",
})

# Prefixes with optional extra rules (see is_allowed_analyst_attribute).
ALLOWED_PREFIXES = ("knowledge.", "inventory.")

MAX_ATTRIBUTE_CHANGES_PER_TURN = 4
MAX_RELATION_CHANGES_PER_TURN = 2
MAX_MILESTONE_CHANGES_PER_TURN = 1
MAX_VITALS_DELTAS_PER_TURN = 2
MAX_SPAWN_ENTITIES_PER_TURN = 3
MAX_DESPAWN_ENTITIES_PER_TURN = 3

_LOCATION_REJECT_PHRASES = (
    "same location as",
    "same place as",
    "near ",
    "next to ",
    "close to ",
    "unknown",
)

_KEY_FORMAT = re.compile(r"^[a-zA-Z0-9_]+(\.[a-zA-Z0-9_-]+)+$")


def is_valid_attribute_key_format(key: str) -> bool:
    return bool(_KEY_FORMAT.match(str(key or "").strip()))


def is_technique_level_key(key: str) -> bool:
    """technique.<technique_id>.level"""
    parts = str(key or "").strip().split(".")
    return len(parts) == 3 and parts[0] == "technique" and parts[2] == "level" and bool(parts[1])


def is_allowed_analyst_attribute(key: str) -> bool:
    """Keys the post-turn analyst may extract and persist."""
    k = str(key or "").strip()
    if not k:
        return False
    if k in ALLOWED_EXACT_KEYS:
        return True
    if is_technique_level_key(k):
        return True
    if k.startswith("vitals."):
        return False
    for prefix in ALLOWED_PREFIXES:
        if k.startswith(prefix) and is_valid_attribute_key_format(k):
            return True
    return False


def is_session_scoped_attribute(key: str) -> bool:
    """Analyst-persisted attributes are isolated per play session (not world-global)."""
    return is_allowed_analyst_attribute(key)


def is_location_value_sane(value: Any) -> bool:
    s = str(value or "").strip().lower()
    if not s or len(s) > 120:
        return False
    return not any(phrase in s for phrase in _LOCATION_REJECT_PHRASES)


def filter_attributes_for_prompt(attrs: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Keep only durable keys for the narrator state block."""
    out: Dict[str, Any] = {}
    for key, val in (attrs or {}).items():
        k = str(key or "").strip()
        if not k:
            continue
        if k.startswith("vitals."):
            out[k] = val
            continue
        if is_allowed_analyst_attribute(k):
            out[k] = val
    return out


def cap_extractions(changes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Limit per-turn analyst commits; prefer combat_state, milestones, vitals, relations, attributes."""
    combat_states = sorted(
        [c for c in changes if c.get("type") == "combat_state"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    milestones = [c for c in changes if c.get("type") == "milestone"]
    vitals = sorted(
        [c for c in changes if c.get("type") == "vitals_delta"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    relations = sorted(
        [c for c in changes if c.get("type") == "relation"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    attributes = sorted(
        [c for c in changes if c.get("type") == "attribute"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    spawns = sorted(
        [c for c in changes if c.get("type") == "spawn_entity"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    despawns = sorted(
        [c for c in changes if c.get("type") == "despawn_entity"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )

    out: List[Dict[str, Any]] = []
    out.extend(combat_states[:1])
    out.extend(spawns[:MAX_SPAWN_ENTITIES_PER_TURN])
    out.extend(despawns[:MAX_DESPAWN_ENTITIES_PER_TURN])
    out.extend(milestones[:MAX_MILESTONE_CHANGES_PER_TURN])
    out.extend(vitals[:MAX_VITALS_DELTAS_PER_TURN])
    out.extend(relations[:MAX_RELATION_CHANGES_PER_TURN])
    out.extend(attributes[:MAX_ATTRIBUTE_CHANGES_PER_TURN])
    return out


def requires_validator_llm(ext: Dict[str, Any]) -> bool:
    """Semantic attribute keys that still need the validator LLM (physical keys bypass in analyst)."""
    if ext.get("type") != "attribute":
        return False
    attr = str(ext.get("attribute") or "").strip()
    if attr == "location.current" or attr.startswith("inventory."):
        return False
    if not is_allowed_analyst_attribute(attr):
        return True
    return False
