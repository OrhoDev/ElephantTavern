"""
Play profile: one adaptive full-engine default.

Legacy ``casual`` / ``simulation`` values are accepted on load and treated as
the same adaptive baseline. Character DM isolation is a session topology
(``character_dm``), not a quality mode.

Core systems (memory, analyst, Lane R + semantic) are always on — product
toggles only cover supplemental extras.
"""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, Optional

PROFILE_ADAPTIVE = "adaptive"
PROFILE_CASUAL = "casual"
PROFILE_SIMULATION = "simulation"
VALID_PROFILES = frozenset({PROFILE_ADAPTIVE, PROFILE_CASUAL, PROFILE_SIMULATION})

# Always-on product cores — not user-offable after merge/load.
CORE_SYSTEM_KEYS: FrozenSet[str] = frozenset({
    "memory",
    "analyst",
    "referenced_entities",
    "referenced_entities_semantic",
})

# Deploy / mid-session allowlist (bools + encounter ints handled separately).
SUPPLEMENTAL_SYSTEM_BOOL_KEYS: FrozenSet[str] = frozenset({
    "inventory",
    "inventory_emergent",
    "techniques",
    "npc_intent",
    "rules_validation",
    "encounters",
    "story_choices",
    "rolls",
    "scene_plan",
    "social_stage",
    "analyst_strict",
    "analyst_fast_path",
})

SUPPLEMENTAL_SYSTEM_INT_KEYS: FrozenSet[str] = frozenset({
    "encounter_max_arrivals",
    "encounter_cooldown_turns",
})

_ADAPTIVE_SYSTEMS: Dict[str, bool] = {
    "inventory": True,
    "inventory_emergent": True,
    "techniques": True,
    "npc_intent": True,
    "rules_validation": True,
    "analyst": True,
    "analyst_fast_path": False,
    "analyst_strict": False,
    "memory": True,
    "encounters": True,
    "referenced_entities": True,
    "referenced_entities_semantic": True,
    "story_choices": False,
    "rolls": False,
    "scene_plan": False,
    "social_stage": True,
}

_CASUAL_SYSTEMS = _ADAPTIVE_SYSTEMS
_SIMULATION_SYSTEMS = _ADAPTIVE_SYSTEMS

# Character DM: same adaptive engine as world Play. Occupancy stays off so a
# one-character sandbox cannot pull extra cast from a source pack. Lane R may
# still inject blurbs from *this* sandbox catalog (locations, kit, lore).
_DM_SYSTEMS: Dict[str, bool] = {
    **_ADAPTIVE_SYSTEMS,
    "encounters": False,
    "referenced_entities": True,
    "referenced_entities_semantic": True,
}


def normalize_play_profile(name: Optional[str]) -> str:
    """Accept legacy casual/simulation; stamp the canonical adaptive profile."""
    raw = str(name or PROFILE_ADAPTIVE).strip().lower()
    if raw in VALID_PROFILES:
        return PROFILE_ADAPTIVE
    return PROFILE_ADAPTIVE


def base_systems_for_profile(
    profile: Optional[str],
    *,
    character_dm: bool = False,
) -> Dict[str, bool]:
    if character_dm:
        return dict(_DM_SYSTEMS)
    _ = normalize_play_profile(profile)
    return dict(_ADAPTIVE_SYSTEMS)


def apply_core_systems(systems: Dict[str, Any]) -> None:
    """In-place: force product cores on (memory, analyst, Lane R + semantic)."""
    if not isinstance(systems, dict):
        return
    for key in CORE_SYSTEM_KEYS:
        systems[key] = True


def apply_supplemental_guards(systems: Dict[str, Any], *, character_dm: bool = False) -> None:
    """In-place inventory/emergent coupling, DM encounters off, analyst-strict."""
    if not isinstance(systems, dict):
        return
    if character_dm:
        systems["encounters"] = False
    if not systems.get("inventory"):
        systems["inventory_emergent"] = False
    apply_analyst_strict_guards(systems)
    apply_core_systems(systems)


def merge_systems(
    profile: Optional[str],
    overrides: Optional[Dict[str, Any]] = None,
    *,
    character_dm: bool = False,
    use_inventory: Optional[bool] = None,
) -> Dict[str, Any]:
    """Apply adaptive defaults, then explicit overrides from Customize / API."""
    from engine.presence.config import DEFAULT_COOLDOWN_TURNS, DEFAULT_MAX_ARRIVALS

    out: Dict[str, Any] = base_systems_for_profile(profile, character_dm=character_dm)
    if use_inventory is not None and not character_dm:
        out["inventory"] = bool(use_inventory)
    if not out.get("inventory"):
        out["inventory_emergent"] = False
    if overrides:
        for key, val in overrides.items():
            if key in CORE_SYSTEM_KEYS:
                continue
            if key in out and isinstance(val, bool):
                out[key] = val
        for key, default in (
            ("encounter_max_arrivals", DEFAULT_MAX_ARRIVALS),
            ("encounter_cooldown_turns", DEFAULT_COOLDOWN_TURNS),
        ):
            if overrides.get(key) is None:
                continue
            try:
                out[key] = max(0, int(overrides[key]))
            except (TypeError, ValueError):
                out[key] = default
    apply_supplemental_guards(out, character_dm=character_dm)
    return out


def patch_live_systems(
    current: Optional[Dict[str, Any]],
    patch: Optional[Dict[str, Any]],
    *,
    character_dm: bool = False,
) -> Dict[str, Any]:
    """Apply a mid-session supplemental-only patch onto existing ``systems``."""
    from engine.presence.config import DEFAULT_COOLDOWN_TURNS, DEFAULT_MAX_ARRIVALS

    out: Dict[str, Any] = dict(current) if isinstance(current, dict) else base_systems_for_profile(
        PROFILE_ADAPTIVE, character_dm=character_dm
    )
    # Ensure all known keys exist before patching.
    base = base_systems_for_profile(PROFILE_ADAPTIVE, character_dm=character_dm)
    for key, val in base.items():
        out.setdefault(key, val)
    if isinstance(patch, dict):
        for key, val in patch.items():
            if key in SUPPLEMENTAL_SYSTEM_BOOL_KEYS and isinstance(val, bool):
                out[key] = val
            elif key in SUPPLEMENTAL_SYSTEM_INT_KEYS and val is not None:
                try:
                    default = (
                        DEFAULT_MAX_ARRIVALS
                        if key == "encounter_max_arrivals"
                        else DEFAULT_COOLDOWN_TURNS
                    )
                    out[key] = max(0, int(val))
                except (TypeError, ValueError):
                    out[key] = default
    apply_supplemental_guards(out, character_dm=character_dm)
    return out


def apply_analyst_strict_guards(systems: Dict[str, bool]) -> None:
    """In-place: Strict Mode keeps the analyst on and turns the opt-in skip off."""
    if not systems.get("analyst_strict"):
        return
    systems["analyst"] = True
    systems["analyst_fast_path"] = False


def defer_analyst_for_systems(systems: Optional[Dict[str, Any]]) -> bool:
    """HTTP play defers the analyst unless Strict Mode is on."""
    return not bool((systems or {}).get("analyst_strict"))


def enable_strict_analyst_runtime(context: Dict[str, Any]) -> None:
    """Force analyst plus validate-retry when ``systems.analyst_strict`` is set."""
    systems = context.get("systems")
    if not isinstance(systems, dict):
        return
    apply_analyst_strict_guards(systems)
    apply_core_systems(systems)
    if not systems.get("analyst_strict"):
        return
    te = context.get("token_economy")
    if not isinstance(te, dict):
        context["token_economy"] = {"analyst_validate_retry": True}
        return
    te["analyst_validate_retry"] = True


def apply_play_profile_to_context(
    context: Dict[str, Any],
    profile: Optional[str],
) -> None:
    """Stamp canonical ``adaptive`` on new sessions.

    Legacy casual/simulation values are accepted and normalized. Character DM
    still shapes *systems* through ``_DM_SYSTEMS``.
    """
    context["play_profile"] = normalize_play_profile(profile)
