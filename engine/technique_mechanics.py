"""Technique combat mechanics — catalog-driven energy cost / cooldown.

Library (and world-merged) technique entries may include::

    "mechanics": {
      "energy_cost": 15,       # integer energy drain (0 = free)
      "cooldown": 2,           # turns of cooldown after use
      "applies_status": "",    # optional status id/name to apply on use
      "requires_technique": "" # optional technique id/name that must be unlocked
    }

Legacy worlds without mechanics still use ``system_math.ability_tiers``.
"""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def empty_mechanics() -> Dict[str, Any]:
    return {
        "energy_cost": 0,
        "cooldown": 0,
        "applies_status": "",
        "requires_technique": "",
    }


def normalize_mechanics(raw: Any) -> Dict[str, Any]:
    base = empty_mechanics()
    if not isinstance(raw, dict):
        return base
    try:
        cost = int(raw.get("energy_cost") if raw.get("energy_cost") is not None else 0)
    except (TypeError, ValueError):
        cost = 0
    try:
        cd = int(raw.get("cooldown") if raw.get("cooldown") is not None else 0)
    except (TypeError, ValueError):
        cd = 0
    base["energy_cost"] = max(0, min(cost, 9999))
    base["cooldown"] = max(0, min(cd, 99))
    base["applies_status"] = str(raw.get("applies_status") or "").strip()
    base["requires_technique"] = str(raw.get("requires_technique") or "").strip()
    return base


def character_knows_technique(character: Optional[Dict[str, Any]], tech_key: str) -> bool:
    """True if character has unlocked / base technique matching id or name."""
    key = str(tech_key or "").strip()
    if not key or not isinstance(character, dict):
        return False
    needle = key.lower()
    owned = list(character.get("base_techniques") or []) + list(
        (character.get("state") or {}).get("unlocked_techniques") or []
    )
    for tech in owned:
        if str(tech).strip().lower() == needle:
            return True
    entry = lookup_technique_entry(key)
    if entry:
        eid = str(entry.get("id") or "").strip().lower()
        ename = str(entry.get("name") or "").strip().lower()
        for tech in owned:
            t = str(tech).strip().lower()
            if t and t in (eid, ename):
                return True
    return False


def technique_requirement_blocker(
    tech_key: str,
    character: Optional[Dict[str, Any]],
    catalog: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Return required technique label if unmet, else None."""
    entry = lookup_technique_entry(tech_key, catalog)
    mech = mechanics_from_entry(entry) or {}
    req = str(mech.get("requires_technique") or "").strip()
    if not req:
        return None
    if character_knows_technique(character, req):
        return None
    req_entry = lookup_technique_entry(req, catalog)
    label = ""
    if isinstance(req_entry, dict):
        label = str(req_entry.get("name") or req_entry.get("id") or "").strip()
    return label or req


def mechanics_from_entry(entry: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return normalized mechanics if the entry defines any meaningful combat numbers."""
    if not isinstance(entry, dict):
        return None
    raw = entry.get("mechanics")
    if not isinstance(raw, dict):
        return None
    # Explicit empty object still counts as authored (cost 0 / cd 0).
    return normalize_mechanics(raw)


def lookup_technique_entry(
    tech_key: str,
    catalog: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Find a technique by id or case-insensitive display name."""
    key = str(tech_key or "").strip()
    if not key:
        return None
    needle = key.lower()

    if isinstance(catalog, dict) and catalog:
        if key in catalog and isinstance(catalog[key], dict):
            return catalog[key]
        for tid, entry in catalog.items():
            if str(tid).lower() == needle and isinstance(entry, dict):
                return entry
            if isinstance(entry, dict) and str(entry.get("name") or "").lower() == needle:
                return entry

    try:
        from engine.library_ops import get_technique, list_techniques
    except Exception:
        return None

    by_id = get_technique(key)
    if by_id:
        return by_id
    try:
        for entry in list_techniques():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("id") or "").lower() == needle:
                return entry
            if str(entry.get("name") or "").lower() == needle:
                return entry
    except Exception:
        return None
    return None


def cost_from_ability_tiers(tech_name: str, config: Dict[str, Any]) -> Tuple[int, int]:
    """Legacy: first matching ability_tiers row."""
    math_cfg = (config or {}).get("system_math") or {}
    tiers = math_cfg.get("ability_tiers") or []
    cost, cd = 0, 0
    lower_tech = str(tech_name or "").lower()
    for tier in tiers:
        if not isinstance(tier, dict):
            continue
        triggers = tier.get("triggers") or []
        if not triggers or "" in triggers:
            cost = int(tier.get("cost", 10) or 0)
            cd = int(tier.get("cooldown", 0) or 0)
            break
        if any(str(t).lower() in lower_tech for t in triggers):
            cost = int(tier.get("cost", 10) or 0)
            cd = int(tier.get("cooldown", 0) or 0)
            break
    return max(0, cost), max(0, cd)


def calculate_technique_cost(
    tech_name: str,
    character: Optional[Dict[str, Any]],
    config: Optional[Dict[str, Any]],
    *,
    catalog: Optional[Dict[str, Any]] = None,
) -> Tuple[int, int]:
    """Return (energy_cost, cooldown). Prefers catalog mechanics, else ability_tiers."""
    entry = lookup_technique_entry(tech_name, catalog)
    mech = mechanics_from_entry(entry)
    if mech is not None:
        cost, cd = int(mech["energy_cost"]), int(mech["cooldown"])
    else:
        cost, cd = cost_from_ability_tiers(tech_name, config or {})

    if not isinstance(character, dict):
        return cost, cd

    math_cfg = (config or {}).get("system_math") or {}
    all_techs = list(character.get("base_techniques") or []) + list(
        (character.get("state") or {}).get("unlocked_techniques") or []
    )
    overrides = math_cfg.get("trait_overrides") or {}
    multiplier = 1.0
    for tech in all_techs:
        if tech in overrides and isinstance(overrides[tech], dict):
            try:
                multiplier *= float(overrides[tech].get("energy_multiplier", 1.0) or 1.0)
            except (TypeError, ValueError):
                pass
    return int(cost * multiplier), cd


def technique_use_blocker(
    character: Optional[Dict[str, Any]],
    tech_name: str,
    config: Optional[Dict[str, Any]] = None,
    *,
    catalog: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Reason ``character`` may not use ``tech_name`` right now, else None.

    Every actor is measured against the same gates: unlock, prerequisite,
    blocking status, cooldown, then energy.
    """
    from engine.status_mechanics import status_blocks_techniques

    tech = str(tech_name or "").strip()
    if not isinstance(character, dict) or not tech:
        return "No actor for that technique."

    name = str(character.get("name") or "The character")
    state = character.get("state") or {}

    if not character_knows_technique(character, tech):
        return f"ACCESS DENIED. {name} has not unlocked '{tech}'."

    req_block = technique_requirement_blocker(tech, character, catalog)
    if req_block:
        return (
            f"ACCESS DENIED. '{tech}' requires '{req_block}' "
            f"before {name} can use it."
        )

    blocker = status_blocks_techniques(state.get("status_effects") or {})
    if blocker:
        return f"ACCESS DENIED. {name} is {blocker} and cannot act."

    cooldowns = state.get("cooldowns") or {}
    remaining = 0
    if isinstance(cooldowns, dict):
        for key, turns in cooldowns.items():
            if str(key).strip().lower() != tech.lower():
                continue
            try:
                remaining = int(turns or 0)
            except (TypeError, ValueError):
                remaining = 0
            break
    if remaining > 0:
        return f"ACCESS DENIED. '{tech}' is on cooldown for {remaining} more turns."

    cost, _cd = calculate_technique_cost(tech, character, config or {}, catalog=catalog)
    stats = state.get("stats") or {}
    if cost > 0 and isinstance(stats, dict) and "energy" in stats:
        try:
            have = int(stats.get("energy") or 0)
        except (TypeError, ValueError):
            have = 0
        if have < cost:
            energy_stat = ((config or {}).get("system_math") or {}).get("energy_stat", "MP")
            return (
                f"ACCESS DENIED. '{tech}' requires {cost} {energy_stat}. "
                f"You only have {have}."
            )
    return None


def commit_technique_use(
    character: Optional[Dict[str, Any]],
    tech_name: str,
    config: Optional[Dict[str, Any]] = None,
    *,
    catalog: Optional[Dict[str, Any]] = None,
    turn_events: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[bool, Optional[str]]:
    """Validate then charge a technique use. Returns ``(ok, blocker_message)``.

    Nothing is mutated when the use is blocked, so a rejected action never
    leaves a partial energy or cooldown charge behind. Used by the player
    preflight and by NPC intent so both obey identical rules.
    """
    blocker = technique_use_blocker(character, tech_name, config, catalog=catalog)
    if blocker:
        return False, blocker

    tech = str(tech_name or "").strip()
    state = character.setdefault("state", {})
    stats = state.setdefault("stats", {})
    cooldowns = state.setdefault("cooldowns", {})
    cost, cd = calculate_technique_cost(tech, character, config or {}, catalog=catalog)

    if cost > 0:
        if isinstance(stats, dict) and "energy" in stats:
            try:
                have = int(stats.get("energy") or 0)
            except (TypeError, ValueError):
                have = 0
            stats["energy"] = max(0, have - cost)
        else:
            # No authored energy pool: never fabricate one to charge against.
            logger.warning(
                "[technique] %r has no stats.energy — not charging %s for %r",
                character.get("name"),
                cost,
                tech,
            )
    if cd > 0:
        cooldowns[tech] = cd

    entry = lookup_technique_entry(tech, catalog)
    mech = mechanics_from_entry(entry) or {}
    applies = str(mech.get("applies_status") or "").strip()
    if applies:
        from engine.status_mechanics import apply_status_to_character

        try:
            stored, turns = apply_status_to_character(character, applies)
        except Exception:
            stored, turns = "", 0
        if stored and turn_events is not None:
            turn_label = "until cleared" if turns < 0 else f"{turns}T"
            turn_events.append({
                "type": "system",
                "text": f"{character.get('name')} gained {stored} ({turn_label})",
            })

    return True, None


def snapshot_technique_charge_state(character: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Capture energy/cooldown/status so a later hard-rule block can roll the charge back."""
    if not isinstance(character, dict):
        return {}
    state = character.get("state") if isinstance(character.get("state"), dict) else {}
    stats = state.get("stats") if isinstance(state.get("stats"), dict) else {}
    return {
        "energy": stats.get("energy"),
        "cooldowns": copy.deepcopy(state.get("cooldowns") or {}),
        "status_effects": copy.deepcopy(state.get("status_effects") or {}),
    }


def restore_technique_charge_state(
    character: Optional[Dict[str, Any]],
    snap: Optional[Dict[str, Any]],
) -> None:
    if not isinstance(character, dict) or not isinstance(snap, dict) or not snap:
        return
    state = character.setdefault("state", {})
    stats = state.setdefault("stats", {})
    if "energy" in snap:
        if snap["energy"] is None:
            stats.pop("energy", None)
        else:
            stats["energy"] = snap["energy"]
    state["cooldowns"] = copy.deepcopy(snap.get("cooldowns") or {})
    state["status_effects"] = copy.deepcopy(snap.get("status_effects") or {})
