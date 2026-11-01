"""
Play profile: one adaptive full-engine default.

Legacy ``casual`` / ``simulation`` values are accepted on load and treated as
the same adaptive baseline. Character DM isolation is a session topology
(``character_dm``), not a quality mode.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

PROFILE_ADAPTIVE = "adaptive"
PROFILE_CASUAL = "casual"
PROFILE_SIMULATION = "simulation"
VALID_PROFILES = frozenset({PROFILE_ADAPTIVE, PROFILE_CASUAL, PROFILE_SIMULATION})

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
    "referenced_entities_semantic": False,
    "story_choices": False,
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
    "referenced_entities_semantic": False,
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
    if not out.get("inventory"):
        out["inventory_emergent"] = False
    if not out.get("referenced_entities"):
        out["referenced_entities_semantic"] = False
    apply_analyst_strict_guards(out)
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
