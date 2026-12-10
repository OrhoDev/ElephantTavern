"""Ensure playable characters expose HP/energy stats for UI and mechanics."""

from __future__ import annotations

from typing import Any, Dict, Optional

from engine.player_instance import default_stats_from_system_math


def _stats_incomplete(stats: Any) -> bool:
    if not isinstance(stats, dict) or not stats:
        return True
    for key in ("hp", "max_hp", "energy", "max_energy"):
        if stats.get(key) is None:
            return True
    return False


def _math_and_config(raw: Optional[Dict[str, Any]]) -> tuple:
    """Accept either ``system_math`` or a full world config."""
    if not isinstance(raw, dict):
        return {}, {}
    if "system_math" in raw or "resource_bars" in raw or "ui_config" in raw:
        math = raw.get("system_math") if isinstance(raw.get("system_math"), dict) else {}
        return math, raw
    return raw, {}


def _system_vital_caps(character: Dict[str, Any], math_cfg: Dict[str, Any]) -> tuple:
    """HP/energy ceiling from ``system_math`` plus matching trait overrides.

    Same numbers the fill path uses as defaults: ``base_max_health`` /
    ``base_max_energy``, or 100 when those are absent, then the last matching
    ``trait_overrides`` row for a technique the character has.
    """
    defaults = default_stats_from_system_math(math_cfg)
    max_hp = int(defaults.get("max_hp") or 100)
    max_energy = int(defaults.get("max_energy") or 100)
    all_techs = list(character.get("base_techniques") or [])
    st = character.get("state") if isinstance(character.get("state"), dict) else {}
    unlocked = st.get("unlocked_techniques") if isinstance(st, dict) else None
    if isinstance(unlocked, list):
        all_techs.extend(unlocked)
    overrides = math_cfg.get("trait_overrides") if isinstance(math_cfg.get("trait_overrides"), dict) else {}
    for tech in all_techs:
        row = overrides.get(tech) if isinstance(overrides, dict) else None
        if not isinstance(row, dict):
            continue
        if row.get("max_health") is not None:
            max_hp = int(row["max_health"])
        if row.get("max_energy") is not None:
            max_energy = int(row["max_energy"])
    return max_hp, max_energy


def _clamp_vitals(stats: Dict[str, Any], max_hp: int, max_energy: int) -> None:
    """Lower hp/energy (and their maxes) that sit above the world cap. Leave the rest."""
    for key, cap in (
        ("hp", max_hp),
        ("max_hp", max_hp),
        ("energy", max_energy),
        ("max_energy", max_energy),
    ):
        val = stats.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            continue
        if val > cap:
            stats[key] = cap


def ensure_character_stats(
    character: Dict[str, Any],
    system_math: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fill missing vitals on a character dict (mutates in place)."""
    if not isinstance(character, dict):
        return character

    st = character.setdefault("state", {})
    if not isinstance(st, dict):
        st = {}
        character["state"] = st

    math_cfg, world_cfg = _math_and_config(system_math)
    existing = st.get("stats") if isinstance(st.get("stats"), dict) else {}
    bars = []
    if world_cfg:
        from engine.resource_bars import fill_bar_stats, refresh_resource_captions, resolve_attached_bars

        bars = resolve_attached_bars(world_cfg)
    max_hp, max_energy = _system_vital_caps(character, math_cfg)
    if not _stats_incomplete(existing):
        _clamp_vitals(existing, max_hp, max_energy)
        if bars:
            fill_bar_stats(existing, bars)
            refresh_resource_captions(character, bars)
        st.setdefault("cooldowns", {})
        return character
    defaults = default_stats_from_system_math(math_cfg)

    merged = {
        "hp": max_hp,
        "max_hp": max_hp,
        "energy": max_energy,
        "max_energy": max_energy,
    }
    if isinstance(existing, dict):
        for key, val in existing.items():
            if val is not None:
                merged[key] = val
    for key in ("hp", "max_hp", "energy", "max_energy"):
        if merged.get(key) is None:
            merged[key] = defaults.get(key, merged.get("max_hp" if "hp" in key else "max_energy", 100))
    _clamp_vitals(merged, max_hp, max_energy)

    st["stats"] = merged
    if bars:
        fill_bar_stats(merged, bars)
        refresh_resource_captions(character, bars)
    st.setdefault("cooldowns", {})
    return character
