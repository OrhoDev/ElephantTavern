"""
Play profiles: Casual (default flagship) vs Simulation (author lab).

Single source of truth for session systems defaults and token economy preset.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

PROFILE_CASUAL = "casual"
PROFILE_SIMULATION = "simulation"
VALID_PROFILES = frozenset({PROFILE_CASUAL, PROFILE_SIMULATION})

_CASUAL_SYSTEMS: Dict[str, bool] = {
    "inventory": True,
    "techniques": True,
    "npc_intent": True,
    "rules_validation": True,
    "analyst": True,
    "memory": True,
    "referenced_entities": True,
    "referenced_entities_semantic": False,
}

_SIMULATION_SYSTEMS: Dict[str, bool] = {
    **_CASUAL_SYSTEMS,
    "referenced_entities_semantic": False,
}

# Character DM: isolated sandbox — Lane R off (no shared catalog blurbs).
_DM_SYSTEMS: Dict[str, bool] = {
    **_CASUAL_SYSTEMS,
    "referenced_entities": False,
    "referenced_entities_semantic": False,
}


def normalize_play_profile(name: Optional[str]) -> str:
    raw = str(name or PROFILE_CASUAL).strip().lower()
    if raw in VALID_PROFILES:
        return raw
    return PROFILE_CASUAL


def base_systems_for_profile(
    profile: Optional[str],
    *,
    character_dm: bool = False,
) -> Dict[str, bool]:
    if character_dm:
        return dict(_DM_SYSTEMS)
    if normalize_play_profile(profile) == PROFILE_SIMULATION:
        return dict(_SIMULATION_SYSTEMS)
    return dict(_CASUAL_SYSTEMS)


def default_token_economy_preset(profile: Optional[str]) -> str:
    """Casual and Simulation default to full prompts unless user overrides."""
    return "off"


def merge_systems(
    profile: Optional[str],
    overrides: Optional[Dict[str, Any]] = None,
    *,
    character_dm: bool = False,
    use_inventory: Optional[bool] = None,
) -> Dict[str, bool]:
    """Apply profile defaults, then explicit overrides from Deployment / API."""
    out = base_systems_for_profile(profile, character_dm=character_dm)
    if use_inventory is not None and not character_dm:
        out["inventory"] = bool(use_inventory)
    if overrides:
        for key, val in overrides.items():
            if key in out and isinstance(val, bool):
                out[key] = val
    if not out.get("referenced_entities"):
        out["referenced_entities_semantic"] = False
    return out


def apply_play_profile_to_context(
    context: Dict[str, Any],
    profile: Optional[str],
    *,
    character_dm: bool = False,
) -> None:
    """Stamp play_profile on context for diagnostics and UI."""
    context["play_profile"] = normalize_play_profile(profile if not character_dm else PROFILE_CASUAL)
