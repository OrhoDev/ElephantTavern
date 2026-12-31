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
    "softened": 0,
    "warm": 0,
    "tender": 0,
    "fond": 0,
    "amused": 0,
    "affectionate": 0,
    "playful": 0,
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

# Stored canonical spelling (aliases map here for stable SQLite values).
MOOD_ALIAS_TO_CANONICAL: dict[str, str] = {
    "annoyed": "irritated",
    "frustrated": "irritated",
    "uneasy": "irritated",
    "pissed": "angry",
    "mad": "angry",
    "upset": "angry",
    "enraged": "furious",
    "livid": "furious",
    "neutral": "calm",
    "fine": "calm",
    "steady": "calm",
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
ALLOWED_PREFIXES = ("knowledge.", "inventory.", "resources.")

MAX_ATTRIBUTE_CHANGES_PER_TURN = 4
MAX_RELATION_CHANGES_PER_TURN = 2
MAX_MILESTONE_CHANGES_PER_TURN = 1
MAX_SECRET_DISCOVER_CHANGES_PER_TURN = 1
MAX_SECRET_INVENT_CHANGES_PER_TURN = 1
MAX_COMPLETE_AGENDA_CHANGES_PER_TURN = 2
MAX_ITINERARY_CHANGES_PER_TURN = 2
MAX_STORYLINE_CHANGES_PER_TURN = 2
MAX_VITALS_DELTAS_PER_TURN = 2
MAX_SPAWN_ENTITIES_PER_TURN = 3
MAX_DESPAWN_ENTITIES_PER_TURN = 3
MAX_TIME_SKIP_CHANGES_PER_TURN = 1
MAX_PROMISE_CHANGES_PER_TURN = 2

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


def is_technique_unlock_key(key: str) -> bool:
    """technique.<technique_id>.unlock"""
    parts = str(key or "").strip().split(".")
    return len(parts) == 3 and parts[0] == "technique" and parts[2] == "unlock" and bool(parts[1])


def is_allowed_analyst_attribute(key: str) -> bool:
    """Keys the post-turn analyst may extract and persist."""
    k = str(key or "").strip()
    if not k:
        return False
    if k in ALLOWED_EXACT_KEYS:
        return True
    if is_technique_level_key(k):
        return True
    if is_technique_unlock_key(k):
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
    if k.startswith("alias."):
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
    canon = MOOD_ALIAS_TO_CANONICAL.get(label, label)
    if canon in MOOD_TIER_BY_LABEL:
        return MOOD_TIER_BY_LABEL[canon]
    if label in MOOD_TIER_BY_LABEL:
        return MOOD_TIER_BY_LABEL[label]
    for known, tier in sorted(MOOD_TIER_BY_LABEL.items(), key=lambda kv: -len(kv[0])):
        if known in label:
            return tier
    return None


def _canonical_mood_spelling(label: str) -> str:
    low = str(label or "").strip().lower()
    if not low:
        return ""
    return MOOD_ALIAS_TO_CANONICAL.get(low, low)


def _snap_unknown_mood_label(raw: str) -> tuple[str, int]:
    """Coarse bucket for labels not in the map; snap to tier canonical."""
    low = str(raw or "").strip().lower()
    if any(w in low for w in ("furious", "rage", "murder", "enraged", "livid", "homicidal")):
        return _MOOD_CANONICAL_FOR_TIER[3], 3
    if any(w in low for w in ("angry", "outraged", "bitter", "humiliated", "ashamed")):
        return _MOOD_CANONICAL_FOR_TIER[2], 2
    if any(
        w in low
        for w in ("soft", "warm", "tender", "fond", "sweet", "glad", "happy", "amused", "playful")
    ):
        return "softened", 0
    if any(w in low for w in ("irrit", "annoy", "wary", "tense", "sad", "hurt", "awkward")):
        return _MOOD_CANONICAL_FOR_TIER[1], 1
    return _MOOD_CANONICAL_FOR_TIER[0], 0


def normalize_mood_label(raw: Any) -> tuple[str, int, List[str]]:
    """Map extractor text to canonical label, tier, and optional flags."""
    flags: List[str] = []
    label = str(raw or "").strip().lower()
    if not label:
        return "", 0, flags

    if label in MOOD_ALIAS_TO_CANONICAL:
        canon = MOOD_ALIAS_TO_CANONICAL[label]
        tier = MOOD_TIER_BY_LABEL.get(canon, 0)
        return canon, tier, flags

    if label in MOOD_TIER_BY_LABEL:
        return _canonical_mood_spelling(label), MOOD_TIER_BY_LABEL[label], flags

    tier = mood_tier(label)
    if tier is not None:
        for known, known_tier in sorted(MOOD_TIER_BY_LABEL.items(), key=lambda kv: -len(kv[0])):
            if known in label and known_tier == tier:
                return _canonical_mood_spelling(known), tier, flags
        return _MOOD_CANONICAL_FOR_TIER.get(tier, "calm"), tier, flags

    canon, tier = _snap_unknown_mood_label(label)
    flags.append("mood_label_snapped")
    return canon, tier, flags


def mood_same_tier(left: Any, right: Any) -> bool:
    """True when two mood values normalize to the same intensity tier."""
    if not str(left or "").strip() and not str(right or "").strip():
        return True
    _, tier_l, _ = normalize_mood_label(left)
    _, tier_r, _ = normalize_mood_label(right)
    return tier_l == tier_r


def mood_labels_for_tier(tier: int) -> List[str]:
    """Distinct canonical spellings per tier for extractor prompts."""
    return sorted(
        {
            _canonical_mood_spelling(name)
            for name, t in MOOD_TIER_BY_LABEL.items()
            if t == tier
        }
    )


def mood_map_prompt_lines() -> str:
    """Compact allowed mood vocabulary for the extractor prompt."""
    lines = ["MOOD LABELS (use only these; compare to Known Schema baselines):"]
    for tier in (0, 1, 2, 3):
        labels = mood_labels_for_tier(tier)
        if labels:
            lines.append(f"  tier {tier}: {', '.join(labels)}")
    lines.append("  Omit status.mood when tier unchanged. At most one tier step from current mood.")
    return "\n".join(lines)


def fill_attribute_baselines(
    changes: List[Dict[str, Any]],
    db_state: Dict[str, Any],
) -> None:
    """Set old_value / _db_old_value from Known Schema (model need not emit them)."""
    if not isinstance(db_state, dict):
        return
    for row in changes:
        if str(row.get("type") or "").strip().lower() != "attribute":
            continue
        ent = str(row.get("entity") or "").strip()
        key = str(row.get("attribute") or "").strip()
        if not ent or not key:
            continue
        attrs = db_state.get(ent)
        if not isinstance(attrs, dict):
            continue
        baseline = attrs.get(key)
        if row.get("old_value") is None:
            row["old_value"] = baseline
        row["_db_old_value"] = baseline


def prepare_mood_attribute_extraction(
    ext: Dict[str, Any],
    entity_state: Dict[str, Any],
) -> None:
    """Snap DB baseline and normalize proposed mood label on the extraction row."""
    key = str(ext.get("attribute") or "").strip()
    if not is_mood_attribute(key):
        return
    db_val = entity_state.get(key) if isinstance(entity_state, dict) else None
    ext["old_value"] = db_val
    ext["_db_old_value"] = db_val
    canon, tier, norm_flags = normalize_mood_label(ext.get("new_value"))
    if canon:
        ext["new_value"] = canon
    ext["mood_tier"] = tier
    for flag in norm_flags:
        if flag and not ext.get("flag"):
            ext["flag"] = flag


def clamp_mood_transition(
    new_value: Any,
    old_value: Any = None,
) -> tuple[Any, Optional[str]]:
    """Clamp mood intensity so labels cannot leap more than one tier from prior."""
    new_canon, new_tier, _ = normalize_mood_label(new_value)
    if not new_canon:
        return new_value, None

    if str(old_value or "").strip():
        _, old_tier, _ = normalize_mood_label(old_value)
    else:
        old_tier = 0
    if old_tier is None:
        old_tier = 0

    if new_tier - old_tier <= MAX_MOOD_TIER_JUMP:
        return new_canon, None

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
    """Collapse a quantity alias onto the stack already on record.

    ``inventory.gold_coins`` is the same stack as ``inventory.gold``.
    A different object that only shares a prefix (``inventory.gold_medallion``)
    stays on its own key. Sharing ``existingkey_`` is not enough.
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
        # Quantity-word alias only (gold_coins → gold). Not every prefix.
        if other == token or other == stripped:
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


def _by_confidence(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(rows, key=lambda x: float(x.get("confidence") or 0), reverse=True)


def split_capped_extractions(
    changes: List[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split a parsed extract into the rows that commit and the rows the cap cuts.

    Winners are unchanged from ``cap_extractions``. Overflow is the same buckets,
    in the same preference order, after each slice. Rows of an unknown type are
    discarded: they never competed for a slot.
    """
    buckets: List[tuple[List[Dict[str, Any]], int]] = [
        (_by_confidence([c for c in changes if c.get("type") == "combat_state"]), 1),
        (_by_confidence([c for c in changes if c.get("type") == "time_skip"]), MAX_TIME_SKIP_CHANGES_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "spawn_entity"]), MAX_SPAWN_ENTITIES_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "despawn_entity"]), MAX_DESPAWN_ENTITIES_PER_TURN),
        ([c for c in changes if c.get("type") == "complete_agenda"], MAX_COMPLETE_AGENDA_CHANGES_PER_TURN),
        ([c for c in changes if c.get("type") == "itinerary"], MAX_ITINERARY_CHANGES_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "storyline"]), MAX_STORYLINE_CHANGES_PER_TURN),
        ([c for c in changes if c.get("type") == "milestone"], MAX_MILESTONE_CHANGES_PER_TURN),
        ([c for c in changes if c.get("type") == "secret_discover"], MAX_SECRET_DISCOVER_CHANGES_PER_TURN),
        (
            sorted(
                [c for c in changes if c.get("type") == "secret_invent"],
                key=lambda row: 0 if len(" ".join(str(row.get("body") or "").split())) >= 12 else 1,
            ),
            MAX_SECRET_INVENT_CHANGES_PER_TURN,
        ),
        ([c for c in changes if c.get("type") == "lore_invalidate"], MAX_MILESTONE_CHANGES_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "vitals_delta"]), MAX_VITALS_DELTAS_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "relation"]), MAX_RELATION_CHANGES_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "promise"]), MAX_PROMISE_CHANGES_PER_TURN),
        (_by_confidence([c for c in changes if c.get("type") == "attribute"]), MAX_ATTRIBUTE_CHANGES_PER_TURN),
    ]
    kept: List[Dict[str, Any]] = []
    overflow: List[Dict[str, Any]] = []
    for rows, limit in buckets:
        n = max(0, int(limit))
        kept.extend(rows[:n])
        overflow.extend(rows[n:])
    return kept, overflow


def cap_extractions(changes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Limit per-turn analyst commits; prefer combat_state, time_skip, milestones, vitals, relations, attributes."""
    kept, _overflow = split_capped_extractions(changes)
    return kept


def requires_validator_llm(ext: Dict[str, Any]) -> bool:
    """Semantic attribute keys that still need the validator LLM (physical keys bypass in analyst)."""
    if ext.get("type") != "attribute":
        return False
    attr = str(ext.get("attribute") or "").strip()
    if attr == "location.current" or attr.startswith("inventory.") or attr.startswith("resources."):
        return False
    if is_mood_attribute(attr):
        return False
    if not is_allowed_analyst_attribute(attr):
        return True
    return False
