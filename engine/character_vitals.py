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

    existing = st.get("stats") if isinstance(st.get("stats"), dict) else {}
    if not _stats_incomplete(existing):
        st.setdefault("cooldowns", {})
        return character

    math_cfg = system_math if isinstance(system_math, dict) else {}
    defaults = default_stats_from_system_math(math_cfg)

    max_hp = int(defaults.get("max_hp") or 100)
    max_energy = int(defaults.get("max_energy") or 100)
    all_techs = list(character.get("base_techniques") or [])
    unlocked = st.get("unlocked_techniques")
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

    st["stats"] = merged
    st.setdefault("cooldowns", {})
    return character
