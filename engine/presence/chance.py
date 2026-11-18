"""Deterministic encounter rolls for occupancy."""

from __future__ import annotations

import hashlib
from typing import Any, Dict


def _stable_fraction(seed: str) -> float:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:12], 16) / float(16**12)


def _encounter_draft_token(context: Dict[str, Any]) -> str:
    """Per-take entropy so regenerate drafts re-roll occupancy independently.

    Prefer ``_regen_nonce`` (set before each regenerate process_turn). Fall back
    to ``active_draft_index`` when present so takes stay distinct without a nonce.
    """
    nonce = str(context.get("_regen_nonce") or "").strip()
    if nonce:
        return f"n:{nonce}"
    try:
        draft = int(context.get("active_draft_index"))
    except (TypeError, ValueError):
        draft = None
    if draft is None:
        try:
            draft = int(context.get("_encounter_draft_index"))
        except (TypeError, ValueError):
            draft = 0
    return f"d:{max(0, draft)}"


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
    draft = _encounter_draft_token(context)
    return f"{sid}|{turn}|{draft}|{site_key}|{entity_key}"


def roll_encounter(
    entity_key: str,
    context: Dict[str, Any],
    site_key: str,
    probability: float,
) -> bool:
    """Return True when the entity passes the chance gate (per draft take + site)."""
    p = float(probability)
    if p >= 1.0:
        return True
    if p <= 0.0:
        return False
    seed = encounter_roll_seed(context, site_key=site_key, entity_key=entity_key)
    return _stable_fraction(seed) < p
