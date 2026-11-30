"""Deterministic HP/CE/condition application from analyst vitals_delta extractions."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.combat_state import sync_incapacitation_from_hp
from engine.status_mechanics import (
    apply_status_to_character,
    remove_status_from_character,
    status_is_known,
)

DEFAULT_DAMAGE_TIERS = {
    "minor": 5,
    "medium": 15,
    "major": 30,
    "fatal": None,
    "none": 0,
}

_VALID_SEVERITIES = frozenset({"minor", "medium", "major", "fatal", "none"})


def damage_tiers_from_context(context: Optional[dict]) -> Dict[str, Optional[int]]:
    sm = (context or {}).get("state_manager")
    cfg = getattr(sm, "config", None) if sm is not None else None
    math = (cfg or {}).get("system_math") or {} if isinstance(cfg, dict) else {}
    raw = math.get("damage_tiers") or {}
    out = dict(DEFAULT_DAMAGE_TIERS)
    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k).strip().lower()
            if key not in _VALID_SEVERITIES:
                continue
            if v is None:
                out[key] = None
            else:
                try:
                    out[key] = int(v)
                except (TypeError, ValueError):
                    pass
    return out


_STATED_HP_LOSS_RE = re.compile(r"(?i)\b(\d+)\s+(?:points?\s+of\s+)?damage\b")
_STATED_HP_GAIN_RE = re.compile(
    r"(?i)\b(\d+)\s+(?:points?\s+of\s+)?healing\b|\bheal(?:s|ed|ing)?\s+(\d+)\b"
)


def stated_hp_delta(context: Optional[dict]) -> Optional[int]:
    """A number the line states as damage or healing, or None when it states none.

    Severity supplies the amount only when this returns None.
    """
    if not isinstance(context, dict):
        return None
    text = str(context.get("_analyst_message") or "").strip()
    if not text:
        text = f"{context.get('_turn_user_input') or ''}\n{context.get('_turn_narration') or ''}"
    loss = _STATED_HP_LOSS_RE.search(text)
    if loss:
        return -int(loss.group(1))
    gain = _STATED_HP_GAIN_RE.search(text)
    if gain:
        raw = gain.group(1) or gain.group(2)
        return int(raw)
    return None


def _seed_hp_from_attribute(character: dict, context: Optional[dict]) -> Optional[int]:
    """The stored ``vitals.hp`` value when the live sheet has no HP stat."""
    from engine.memory.attributes import get_active_attributes
    from engine.memory.identity import get_entity_id_by_name, world_id_from_context

    name = str(character.get("name") or "").strip()
    if not name or not isinstance(context, dict):
        return None
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return None
    eid = get_entity_id_by_name(name, world_id=world_id)
    if not eid:
        return None
    raw = get_active_attributes(int(eid)).get("vitals.hp")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return None


def severity_to_hp_delta(severity: str, character: dict, context: Optional[dict]) -> int:
    sev = str(severity or "none").strip().lower()
    if sev not in _VALID_SEVERITIES or sev in ("none",):
        return 0
    tiers = damage_tiers_from_context(context)
    if sev == "fatal":
        stats = (character.get("state") or {}).get("stats") or {}
        try:
            return -int(stats.get("hp", 0))
        except (TypeError, ValueError):
            return 0
    val = tiers.get(sev, 0)
    return -int(val) if val else 0


def _norm_condition(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    if not s or s.lower() in ("none", "null", ""):
        return None
    return s


def apply_vitals_delta(
    character: dict,
    delta: dict,
    context: Optional[dict],
    turn_events: Optional[List[dict]] = None,
) -> Tuple[bool, Set[str]]:
    """
    Apply vitals_delta to in-memory character state.
    Returns (changed, applied_kinds) where kinds are hp, ce, condition subsets.

    Kinds the character has no stat for are left untouched and reported on the
    delta as `unapplied_kinds`; `state.stats` is the source of truth here, and
    `push_state_to_db` mirrors it into the `vitals.*` attributes afterwards.
    """
    if not character or not isinstance(delta, dict):
        return False, set()

    applied: Set[str] = set()
    st = character.setdefault("state", {})
    stats = st.setdefault("stats", {})
    name = str(character.get("name") or delta.get("entity") or "")

    severity = str(delta.get("impact_severity") or "none").strip().lower()
    stated = stated_hp_delta(context)
    if stated is not None:
        hp_delta = stated
    else:
        hp_delta = severity_to_hp_delta(severity, character, context)
    if hp_delta != 0 and "hp" not in stats:
        seeded = _seed_hp_from_attribute(character, context)
        if seeded is not None:
            stats["hp"] = seeded

    try:
        ce_delta = int(delta.get("ce_delta") or 0)
    except (TypeError, ValueError):
        ce_delta = 0

    cond_add = _norm_condition(delta.get("condition_applied"))
    cond_rem = _norm_condition(delta.get("condition_removed"))

    # A delta whose stat is not tracked on this character cannot land. Record it
    # so a partially-applied change is not reported as a clean commit.
    unapplied: Set[str] = set()

    if hp_delta != 0 and "hp" not in stats:
        unapplied.add("hp")
    if hp_delta != 0 and "hp" in stats:
        before = int(stats.get("hp", 0))
        max_hp = stats.get("max_hp")
        new_hp = before + hp_delta
        if max_hp is not None:
            try:
                new_hp = min(int(max_hp), new_hp)
            except (TypeError, ValueError):
                pass
        stats["hp"] = max(0, new_hp)
        applied.add("hp")
        if turn_events is not None and hp_delta < 0:
            turn_events.append({
                "type": "impact",
                "text": f"{name} took {abs(hp_delta)} damage.",
            })
            if stats["hp"] <= 0 and turn_events is not None:
                turn_events.append({
                    "type": "impact",
                    "text": f"{name} is defeated.",
                })

    if ce_delta != 0:
        # Mirror the HP rule: never fabricate an energy pool on a character that
        # does not track one.
        ce_key = "ce" if "ce" in stats else "energy"
        if ce_key in stats:
            try:
                cur = int(stats.get(ce_key, 0))
            except (TypeError, ValueError):
                cur = 0
            stats[ce_key] = max(0, cur + ce_delta)
            applied.add("ce")
        else:
            unapplied.add("ce")

    # Conditions run through the status catalog so an analyst-reported effect gets
    # real ticks and blockers, not a bare label. An unauthored effect is dropped.
    if cond_rem and remove_status_from_character(character, cond_rem):
        applied.add("condition")
    if cond_add:
        if status_is_known(cond_add):
            apply_status_to_character(character, cond_add)
            applied.add("condition")
        else:
            unapplied.add("condition")

    if unapplied:
        delta["unapplied_kinds"] = sorted(unapplied)

    if applied:
        sync_incapacitation_from_hp(character)
        return True, applied
    return False, applied


def ghost_command_target(cmd: str) -> Optional[str]:
    """Extract target entity name from a normalized slash command."""
    parts = (cmd or "").strip().split()
    if len(parts) < 3:
        return None
    if parts[0] in ("/damage", "/heal"):
        return parts[2].strip('"\'')
    if parts[0] == "/stat" and len(parts) >= 4:
        return parts[3].strip('"\'')
    if parts[0] == "/condition":
        return parts[-1].strip('"\'')
    return None


def ghost_command_kind(cmd: str) -> Optional[str]:
    parts = (cmd or "").strip().split()
    if not parts:
        return None
    if parts[0] in ("/damage", "/heal"):
        return "hp"
    if parts[0] == "/stat" and len(parts) >= 2 and parts[1].lower() == "ce":
        return "ce"
    if parts[0] == "/condition":
        return "condition"
    return None


def _entity_keys_match(applied_key: str, target: str) -> bool:
    a = str(applied_key or "").strip().lower()
    t = str(target or "").strip().lower()
    if not a or not t:
        return False
    if a == t or a in t or t in a:
        return True
    return False


def is_allowed_narrator_ghost(cmd: str) -> bool:
    """Narrator SYS_COMMAND may only fall back to Python HP math."""
    parts = (cmd or "").strip().split()
    if not parts:
        return False
    return parts[0] in ("/damage", "/heal")


def should_skip_ghost_command(
    cmd: str,
    vitals_applied: Dict[str, Set[str]],
) -> bool:
    """Skip ghost apply when analyst already committed the same stat class for entity."""
    if not is_allowed_narrator_ghost(cmd):
        return True
    target = ghost_command_target(cmd)
    kind = ghost_command_kind(cmd)
    if not target or not kind:
        return False
    t = target.strip().lower()
    for ent_key, kinds in (vitals_applied or {}).items():
        if _entity_keys_match(ent_key, t) and kind in kinds:
            return True
    return False
