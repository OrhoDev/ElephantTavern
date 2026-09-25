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

# Mood intensity tiers (0 calm → 3 extreme). Python clamps jumps so slight
# negatives cannot become "furious" in one turn without matching prior intensity.
MOOD_TIER_BY_LABEL: dict[str, int] = {
    "calm": 0,
    "neutral": 0,
    "composed": 0,
    "content": 0,
    "relaxed": 0,
    "steady": 0,
    "fine": 0,
    "uneasy": 1,
    "wary": 1,
    "irritated": 1,
    "annoyed": 1,
    "hurt": 1,
    "awkward": 1,
    "uncomfortable": 1,
    "tense": 1,
    "guarded": 1,
    "disappointed": 1,
    "frustrated": 1,
    "nervous": 1,
    "concerned": 1,
    "worried": 1,
    "sad": 1,
    "angry": 2,
    "upset": 2,
    "resentful": 2,
    "distressed": 2,
    "ashamed": 2,
    "afraid": 2,
    "scared": 2,
    "humiliated": 2,
    "bitter": 2,
    "outraged": 2,
    "furious": 3,
    "enraged": 3,
    "livid": 3,
    "devastated": 3,
    "terrified": 3,
    "hysterical": 3,
    "homicidal": 3,
    "murderous": 3,
    "rage": 3,
}

_MOOD_CANONICAL_FOR_TIER = {
    0: "calm",
    1: "irritated",
    2: "angry",
    3: "furious",
}

MAX_MOOD_TIER_JUMP = 1
_MOOD_ATTRIBUTE_KEYS = frozenset({"status.mood", "status.emotional_state"})

# Prefixes with optional extra rules (see is_allowed_analyst_attribute).
ALLOWED_PREFIXES = ("knowledge.", "inventory.")

MAX_ATTRIBUTE_CHANGES_PER_TURN = 4
MAX_RELATION_CHANGES_PER_TURN = 2
MAX_MILESTONE_CHANGES_PER_TURN = 1
MAX_COMPLETE_AGENDA_CHANGES_PER_TURN = 2
MAX_VITALS_DELTAS_PER_TURN = 2
MAX_SPAWN_ENTITIES_PER_TURN = 3
MAX_DESPAWN_ENTITIES_PER_TURN = 3
MAX_TIME_SKIP_CHANGES_PER_TURN = 1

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
    """Play-session attributes are isolated per save, not world-global."""
    k = str(key or "").strip()
    if k.startswith("vitals."):
        return True
    return is_allowed_analyst_attribute(key)


def is_location_value_sane(value: Any) -> bool:
    s = str(value or "").strip().lower()
    if not s or len(s) > 120:
        return False
    return not any(phrase in s for phrase in _LOCATION_REJECT_PHRASES)


def is_mood_attribute(key: str) -> bool:
    return str(key or "").strip().lower() in _MOOD_ATTRIBUTE_KEYS


def mood_tier(value: Any) -> Optional[int]:
    """Return intensity tier for a known mood label, else None."""
    label = str(value or "").strip().lower()
    if not label:
        return None
    if label in MOOD_TIER_BY_LABEL:
        return MOOD_TIER_BY_LABEL[label]
    # Phrase containment for model variants ("quietly furious", "mildly annoyed").
    for known, tier in sorted(MOOD_TIER_BY_LABEL.items(), key=lambda kv: -len(kv[0])):
        if known in label:
            return tier
    return None


def clamp_mood_transition(
    new_value: Any,
    old_value: Any = None,
) -> tuple[Any, Optional[str]]:
    """Clamp mood intensity so slight negatives cannot leap to extreme labels.

    Returns ``(value, flag)`` where flag is set when the label was softened.
    Unknown free-text that does not match a known tier is left unchanged.
    """
    raw = str(new_value or "").strip()
    if not raw:
        return new_value, None

    new_tier = mood_tier(raw)
    if new_tier is None:
        return raw, None

    old_tier = mood_tier(old_value)
    if old_tier is None:
        # Fresh / blank prior mood — treat as calm baseline.
        old_tier = 0

    if new_tier - old_tier <= MAX_MOOD_TIER_JUMP:
        # Normalize known synonyms to a stable spelling when possible.
        canon = raw.lower()
        if canon in MOOD_TIER_BY_LABEL:
            return canon, None
        return raw, None

    capped = old_tier + MAX_MOOD_TIER_JUMP
    return _MOOD_CANONICAL_FOR_TIER.get(capped, "irritated"), "mood_intensity_clamped"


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


_QUANTITY_NOISE_TOKENS = ("coins", "coin", "pieces", "piece", "count", "amount", "total")


def _inventory_item_token(key: str) -> str:
    return str(key or "").strip().lower()[len("inventory."):]


def snap_inventory_key(key: str, existing_keys: Any) -> str:
    """Collapse an invented inventory key onto an equivalent one already on record.

    The extractor tends to coin variants ("inventory.gold_coins" when
    "inventory.gold" exists), which forks one item into two pieces of state and
    hides preconditions from any check that looks at the original key.
    """
    k = str(key or "").strip()
    if not k.lower().startswith("inventory.") or not existing_keys:
        return k

    known = [str(e) for e in existing_keys if str(e).lower().startswith("inventory.")]
    if k in known:
        return k

    token = _inventory_item_token(k)
    if not token:
        return k

    stripped = token
    for noise in _QUANTITY_NOISE_TOKENS:
        stripped = stripped.removesuffix(f"_{noise}").removesuffix(noise)
    stripped = stripped.strip("_") or token

    for candidate in known:
        other = _inventory_item_token(candidate)
        if not other:
            continue
        if other == token or other == stripped:
            return candidate
        if token.startswith(f"{other}_") or stripped == other:
            return candidate
    return k


def inventory_precondition_conflict(
    key: str, old_value: Any, db_value: Any, new_value: Any
) -> Optional[str]:
    """Deterministic precondition check for inventory changes — no LLM involved.

    Catches the two cases arithmetic can settle on its own: a change asserted
    from a premise that contradicts recorded state, and a count driven negative.
    """
    if not str(key or "").strip().lower().startswith("inventory."):
        return None

    def _num(val: Any) -> Optional[float]:
        if isinstance(val, bool):
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    new_num = _num(new_value)
    if new_num is not None and new_num < 0:
        return f"{key} would go negative ({new_num:g})"

    if db_value is None:
        return None
    stated = str(old_value or "").strip().lower()
    if stated in ("", "none", "null", "unknown"):
        return None

    db_num = _num(db_value)
    if db_num is None:
        return None

    old_num = _num(old_value)
    if old_num is not None:
        if old_num != db_num:
            return f"{key} claimed to be {old_num:g} but record shows {db_num:g}"
        return None

    # A counted resource asserted as a plain have/have-not is a false premise.
    if stated in ("true", "false", "yes", "no"):
        return f"{key} is a count ({db_num:g}) but was asserted as {stated!r}"
    return None


def cap_extractions(changes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Limit per-turn analyst commits; prefer combat_state, time_skip, milestones, vitals, relations, attributes."""
    combat_states = sorted(
        [c for c in changes if c.get("type") == "combat_state"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    time_skips = sorted(
        [c for c in changes if c.get("type") == "time_skip"],
        key=lambda x: float(x.get("confidence") or 0),
        reverse=True,
    )
    milestones = [c for c in changes if c.get("type") == "milestone"]
    complete_agendas = [c for c in changes if c.get("type") == "complete_agenda"]
    lore_invalidates = [c for c in changes if c.get("type") == "lore_invalidate"]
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
    out.extend(time_skips[:MAX_TIME_SKIP_CHANGES_PER_TURN])
    out.extend(spawns[:MAX_SPAWN_ENTITIES_PER_TURN])
    out.extend(despawns[:MAX_DESPAWN_ENTITIES_PER_TURN])
    out.extend(complete_agendas[:MAX_COMPLETE_AGENDA_CHANGES_PER_TURN])
    out.extend(milestones[:MAX_MILESTONE_CHANGES_PER_TURN])
    out.extend(lore_invalidates[:MAX_MILESTONE_CHANGES_PER_TURN])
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
    if is_mood_attribute(attr):
        return False
    if not is_allowed_analyst_attribute(attr):
        return True
    return False
