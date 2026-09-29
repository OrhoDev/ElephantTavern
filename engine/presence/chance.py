"""Deterministic encounter rolls for occupancy."""

from __future__ import annotations

import hashlib
from typing import Any, Dict


def _stable_fraction(seed: str) -> float:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:12], 16) / float(16**12)


def encounter_roll_seed(
    context: Dict[str, Any],
    *,
    site_key: str,
    entity_key: str,
) -> str:
    sid = str(
        context.get("memory_session_id")
        or context.get("session_id")
        or "default"
    )
    turn = int(context.get("turn_count") or 0)
    return f"{sid}|{turn}|{site_key}|{entity_key}"


def roll_encounter(
    entity_key: str,
    context: Dict[str, Any],
    site_key: str,
    probability: float,
) -> bool:
    """Return True when the entity passes the chance gate (deterministic per turn/site)."""
    p = float(probability)
    if p >= 1.0:
        return True
    if p <= 0.0:
        return False
    seed = encounter_roll_seed(context, site_key=site_key, entity_key=entity_key)
    return _stable_fraction(seed) < p
